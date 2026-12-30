"""Real ttk shell contracts; all execution belongs on the Windows runner."""
import gc
import pytest

from spt_desktop.ui_copy import copy_text


def widgets(root):
    for child in root.winfo_children():
        yield child
        yield from widgets(child)


def test_design_b_view_requires_selected_scope_and_keeps_stop_available(shell):
    from spt_desktop.workspace_view import WorkspaceView

    root, legacy, calls = shell
    actions = ('settings', 'cases', 'spt', 'mpn', 'faktur', 'kkp_ews', 'kkp',
               'audit_program', 'merge_sedotan', 'resume', 'upload', 'open', 'stop')
    handlers = {action: lambda key=action: calls.append(key) for action in actions}
    view = WorkspaceView(root, handlers, lambda case, year: calls.append((case, year)))
    legacy.pack_forget()
    view.pack(fill='both', expand=True)
    root.update()
    view.set_cases([('CASE-1', 'Synthetic WP | CASE-1', ('2025',))], partial=True)
    assert view.year.get() == ''
    assert view.download_buttons['spt'].instate(['disabled'])
    view.resume_button.invoke()
    assert calls[-1] == 'resume'
    view.case_picker.current(0)
    view.case_picker.event_generate('<<ComboboxSelected>>')
    assert view.year.get() == ''
    assert calls[-1] == ('CASE-1', '')
    view.year.set('2025')
    view.year_picker.event_generate('<<ComboboxSelected>>')
    assert calls[-1] == ('CASE-1', '2025')
    view.set_job_state(active=True, scoped=True, stopping=False)
    assert view.download_buttons['spt'].instate(['disabled'])
    assert view.resume_button.instate(['disabled'])
    view.stop_button.invoke()
    assert calls[-1] == 'stop'


def test_design_b_keeps_results_beside_cards_at_reference_width(shell):
    from spt_desktop.workspace_view import WorkspaceView

    root, legacy, _ = shell
    actions = ('settings', 'cases', 'spt', 'mpn', 'faktur', 'kkp_ews', 'kkp',
               'audit_program', 'merge_sedotan', 'resume', 'upload', 'open', 'stop')
    view = WorkspaceView(root, dict.fromkeys(actions, lambda: None), lambda case, year: None)
    legacy.pack_forget()
    view.pack(fill='both', expand=True)
    for width in (900, 540):
        root.geometry(f'{view.px(width)}x{view.px(390)}')
        root.update()
        body = view.open_button.master
        first = view.download_buttons['spt']
        last = view.download_buttons['kkp_ews']
        assert body.winfo_ismapped()
        if width == 900:
            assert body.winfo_rootx() > last.winfo_rootx() + last.winfo_width()
            assert body.winfo_rooty() < first.winfo_rooty()
        else:
            assert body.winfo_rootx() < last.winfo_rootx()
            assert body.winfo_rooty() > last.winfo_rooty()
        assert view.stop_button.winfo_ismapped()
        assert view.stop_button.winfo_rooty() + view.stop_button.winfo_height() <= (
            view.winfo_rooty() + view.winfo_height())


def test_design_b_scope_change_refuses_delayed_result(shell):
    from spt_desktop.workspace_view import WorkspaceView

    root, legacy, _ = shell
    actions = ('settings', 'cases', 'spt', 'mpn', 'faktur', 'kkp_ews', 'kkp',
               'audit_program', 'merge_sedotan', 'resume', 'upload', 'open', 'stop')
    view = WorkspaceView(root, dict.fromkeys(actions, lambda: None), lambda case, year: None)
    legacy.pack_forget()
    view.pack()
    root.update()
    cases = [('A', 'Synthetic A', ()), ('B', 'Synthetic B', ())]
    view.set_cases(cases, partial=False, selected_case='A', year='2025')
    view.set_job_state(active=False, scoped=True, stopping=False)
    generation = view.results_generation
    view.set_results('Synthetic A/2025', {'spt': 'receipt'}, generation=generation)
    assert view.open_button.instate(['!disabled'])

    view.case_picker.current(1)
    view.case_picker.event_generate('<<ComboboxSelected>>')
    view.set_results('Synthetic A/2025', {'spt': 'receipt'})
    view.set_results('Synthetic A/2025', {'spt': 'receipt'}, generation=generation)
    view.set_results('Synthetic A/2025', {'spt': 'receipt'}, generation=view.results_generation)
    assert view.year.get() == ''
    assert view.download_buttons['spt'].instate(['disabled'])
    assert view.open_button.instate(['disabled'])
    assert view.badges['spt'].cget('text') == copy_text('workspace.result.unverified')

    view.set_cases(cases, partial=False, selected_case='B', year='2025')
    view.set_job_state(active=False, scoped=True, stopping=False)
    view.set_results('Synthetic B/2025', {'spt': 'receipt'}, generation=view.results_generation)
    assert view.open_button.instate(['!disabled'])
    view.set_cases(cases[:1], partial=False)
    view.set_results('Synthetic B/2025', {'spt': 'receipt'})
    assert view.open_button.instate(['disabled'])
    assert view.download_buttons['spt'].instate(['disabled'])


def test_design_b_terminal_status_does_not_override_fresh_badges(shell, tmp_path, monkeypatch):
    from dataclasses import replace

    from spt_desktop import app_workspace
    from spt_desktop.app import App
    from spt_gui import _SelfTestController

    root, legacy, _ = shell
    legacy.pack_forget()
    folder = tmp_path / '0000000000000001 - Synthetic WP' / '2025'
    receipt = {
        'folder': str(folder), 'proof': 'a' * 64,
        'spt': 'missing', 'mpn': 'complete', 'faktur': 'unverified', 'kkp_ews': 'missing',
    }
    monkeypatch.setattr(app_workspace, 'read_workspace_results',
                        lambda *_: (receipt.copy(), {}))
    app = App(root, tmp_path / 'private', controller=_SelfTestController(), design_b=True)
    try:
        view = app.view
        view.show_my_cases('complete', [['0000000000000001', 'Synthetic WP', '', 'A', 'Review']])
        view._select_scope('A', '2025')
        view._future[1].result(timeout=5)
        view.poll_results()
        assert view.badges['mpn'].cget('text') == copy_text('workspace.result.complete')

        receipt['mpn'] = 'partial'
        app.controller.operation = 'faktur'
        app._ui_state = replace(app._ui_state, terminal_status='COMPLETE',
                                output=str(folder / 'Detail Faktur'))
        app._dispatch_event_followup('terminal', {})
        view._future[1].result(timeout=5)
        view.poll_results()
        assert view.badges['faktur'].cget('text') == copy_text('workspace.result.unverified')
        assert view.badges['mpn'].cget('text') == copy_text('workspace.result.partial')
    finally:
        app._dispose()
        app.view.destroy()


def test_design_b_reader_failure_logs_without_exposing_result_details(shell, tmp_path):
    from concurrent.futures import Future
    import json

    from spt_desktop import diagnostics
    from spt_desktop.app import App
    from spt_gui import _SelfTestController
    from test_diagnostics import records

    root, legacy, _ = shell
    legacy.pack_forget()
    app = App(root, tmp_path / 'private', controller=_SelfTestController(), design_b=True)
    try:
        view = app.view
        failed = Future()
        failed.set_exception(ValueError('SYNTHETIC PRIVATE READER OUTPUT'))
        view._future = (view.results_generation, failed)
        logs = tmp_path / 'logs'
        with diagnostics.session(logs, 'gui', level='INFO') as log:
            view.poll_results()
            assert log.flush()
        assert view.open_button.instate(['disabled'])
        rows = records(logs)
        failure, = [row for row in rows if row['event'] == 'gui.poll_failed']
        assert failure['operation'] == 'offline'
        assert failure['error']['type'] == 'ValueError'
        assert 'SYNTHETIC PRIVATE READER OUTPUT' not in json.dumps(rows)
    finally:
        app._dispose()
        app.view.destroy()


def settle(root):
    import tkinter as tk
    finished = tk.BooleanVar(root)
    root.after(220, lambda: finished.set(True))
    root.wait_variable(finished)
    root.update_idletasks()


@pytest.fixture
def shell():
    from spt_desktop.ui_views import MainView
    import tkinter as tk
    root = tk.Tk()
    errors, calls = [], []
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
        root.geometry('1120x800')
        settle(root)
        yield root, view, calls
    finally:
        if view is not None:
            view.dispose()
        for callback in root.tk.splitlist(root.tk.call('after', 'info')):
            root.after_cancel(callback)
        root.destroy()
        del view
        gc.collect()
        assert not errors, f'Unexpected Tk callback error: {errors!r}'


def test_shell_has_one_real_heading_and_action_buttons(shell):
    root, view, calls = shell
    import tkinter.ttk as ttk
    headings = [w for w in widgets(root) if isinstance(w, ttk.Label)
                and str(w.cget('style')) == 'Title.TLabel']
    assert len(headings) == 1 and headings[0] is view.heading
    assert view.heading.cget('text') == copy_text('app.title')
    assert view.status.get() == ''
    assert [w.cget('text') for w in widgets(root) if isinstance(w, ttk.Label)].count(
        copy_text('results.location_hint')) == 1
    assert not hasattr(view, 'stage_strip') and not hasattr(view, 'stage_labels')
    labels = [str(w.cget('text')) for w in widgets(root) if isinstance(w, ttk.Label)]
    assert not any(text.startswith(f'{number} · ') for text in labels for number in range(1, 5))
    assert not [w for w in widgets(view) if isinstance(w, ttk.Entry)]
    assert view.start_button.cget('text') == copy_text('action.start')
    assert tuple(button.cget('text') for button in view._tool_buttons) == tuple(
        copy_text(key) for key in (
            'tools.faktur', 'tools.mpn', 'tools.kkp', 'tools.kkp_ews',
            'tools.kkp_ews_upload', 'tools.resume', 'tools.audit_program',
            'tools.merge_sedotan'))
    assert all(button.winfo_ismapped() for button in view._tool_buttons)
    assert calls == []
    view.kkp_ews_upload_button.invoke()
    assert calls == ['kkp_ews_upload']
    view.resume_button.invoke()
    assert calls == ['kkp_ews_upload', 'resume']
    view.merge_sedotan_button.invoke()
    view.start_button.invoke()
    assert calls == ['kkp_ews_upload', 'resume', 'merge_sedotan', 'start']


def test_my_cases_reflows_with_literal_rows_and_refresh_is_locked_during_jobs(shell):
    root, view, calls = shell
    root.geometry(f'{view.px(1120)}x{view.px(800)}')
    settle(root)
    assert int(view.my_cases_panel.grid_info()['column']) == 2
    view.my_cases_refresh.invoke()
    assert calls == ['my_cases']
    view.set_busy(True)
    view.my_cases_refresh.invoke()
    assert calls == ['my_cases']
    view.show_my_cases('partial', [['0000000000001234', 'Synthetic', '2025', 'TEST-001', 'Synthetic step']])
    root.geometry(f'{view.px(620)}x{view.px(640)}')
    settle(root)
    assert int(view.my_cases_panel.grid_info()['row']) == 2
    assert int(view.my_cases_panel.grid_info()['column']) == 0
    tree = view.my_cases_tree
    assert tree.set(tree.get_children()[0], 'npwp') == '0000000000001234'
    assert view.my_cases_status_label.cget('text') == 'Daftar belum lengkap. 1 kasus ditampilkan.'


def test_kkp_replacement_preview_replaces_rows_and_requests_consent_again(shell):
    from spt_desktop.kkp_window import KkpWindow

    root, _, _ = shell
    replies = []

    def respond(request_id, payload):
        replies.append((request_id, payload))
        return True

    window = KkpWindow(root, '2025', lambda _: None, respond, lambda: None)
    row = {'tax': 'SPT Masa PPN', 'period': 'Januari 2025', 'worksheet': 'Synthetic worksheet',
           'tax_object': 'Synthetic object', 'exists': False}
    preview = {'step': 'confirm', 'rows': [row], 'tin_suffix': '0000', 'process': 'Pemeriksaan'}
    try:
        window.present('first', preview)
        window.advance.invoke()
        assert window.confirmed and len(replies) == 1
        window.present('next', {**preview, 'rows': [{**row, 'exists': True}]})
        assert not window.confirmed and len(replies) == 1
        assert window.preview.get_children() == ('1',)
        assert window.preview.set('1', 'status') == copy_text('kkp.row.existing')
        assert window.prompt.get().startswith(copy_text('kkp.review.refreshed'))
        window.advance.invoke()
        assert window.confirmed and [request_id for request_id, _ in replies] == ['first', 'next']
        assert replies[0][1]['digest'] != replies[1][1]['digest']
    finally:
        window.destroy()


@pytest.mark.parametrize(('confirmed', 'existing', 'processed'), [
    (False, False, 1),
    (True, True, 1),
    (True, False, 0),
])
def test_kkp_reminder_requires_new_confirmed_verified_rows(shell, monkeypatch, confirmed, existing, processed):
    from spt_desktop import kkp_window

    root, _, _ = shell
    monkeypatch.setattr(kkp_window.messagebox, 'showinfo',
                        lambda *_args, **_kwargs: pytest.fail('Unverified or unchanged batch reminder'))
    window = kkp_window.KkpWindow(root, '2025', lambda _: None, lambda *_: True, lambda: None)
    try:
        row = {'tax': 'SPT Masa PPN', 'period': 'Januari 2025', 'worksheet': 'Synthetic worksheet',
               'tax_object': 'Synthetic object', 'exists': existing}
        window._working(True)
        window.present('first', {'step': 'confirm', 'rows': [row], 'tin_suffix': '0000',
                                 'process': 'Pemeriksaan'})
        if confirmed:
            window.advance.invoke()
        window.update_job({'type': 'terminal', 'status': 'COMPLETE', 'processed': processed, 'total': 1})
        assert not window._active and window.load.instate(['!disabled'])
    finally:
        window.destroy()


def test_compact_stacks_actions_above_information_without_hiding_it(shell):
    root, view, _ = shell
    from spt_desktop.ui_state import begin_export
    state = begin_export('job-a', '0000000000000001', '2025')
    view.render(state, active=True)
    root.geometry('640x560')
    settle(root)
    assert view.actions_panel.winfo_ismapped() and view.info_panel.winfo_ismapped()
    assert view.actions_panel.winfo_y() < view.info_panel.winfo_y()
    assert view.scope_panel.winfo_ismapped() and view.progress_panel.winfo_ismapped()
    assert view.scope_npwp.get() == '0000000000000001' and view.scope_year.get() == '2025'
    root.geometry('1120x800')
    settle(root)
    assert view.info_panel.winfo_x() > view.actions_panel.winfo_x()


def test_render_reuses_widgets_and_does_not_steal_focus(shell):
    root, view, _ = shell
    from spt_desktop.ui_state import begin_export, reduce_export
    state = begin_export('job-a', '0000000000000001', '2025')
    state = reduce_export(state, {'job_id': 'job-a', 'type': 'progress', 'stage': 'details',
        'percent': 30, 'processed': 1, 'total': 3, 'verified': 1}, controller_active=True)
    view.render(state, active=True)
    settle(root)
    root.focus_force()
    view.stop_button.focus_set()
    root.update_idletasks()
    before = tuple(str(w) for w in widgets(root))
    focus = root.focus_get()
    for _ in range(100):
        view.render(state, active=True)
    root.update_idletasks()
    assert tuple(str(w) for w in widgets(root)) == before
    assert root.focus_get() == focus
    assert view.percent.get() == '30%' and int(view.bar['value']) == 30


def test_reflow_has_one_pending_callback_and_dispose_cancels_only_its_own(shell):
    root, view, _ = shell
    unrelated = root.after(60000, lambda: None)
    before = set(root.tk.splitlist(root.tk.call('after', 'info')))
    for _ in range(20):
        view.request_reflow()
    after = set(root.tk.splitlist(root.tk.call('after', 'info')))
    assert len(after - before) == 1
    view.dispose()
    remaining = set(root.tk.splitlist(root.tk.call('after', 'info')))
    assert unrelated in remaining and not (after - before) & remaining


@pytest.mark.parametrize('geometry', ['1120x800', '640x560'])
def test_unchanged_shell_reflow_keeps_visible_panels_mapped(shell, geometry):
    """A redundant layout must not hide/remap the action and information panels."""
    root, view, _ = shell
    root.geometry(geometry)
    settle(root)
    panels = (view.actions_panel, view.info_panel)
    assert all(panel.winfo_ismapped() for panel in panels)
    unmaps = []
    bindings = [(panel, panel.bind('<Unmap>', lambda event: unmaps.append(str(event.widget)), add='+'))
                for panel in panels]
    try:
        view.request_reflow()
        settle(root)
        assert all(panel.winfo_ismapped() for panel in panels)
        assert unmaps == [], 'Unchanged shell reflow hid visible panels before mapping them again'
    finally:
        for panel, token in bindings:
            panel.unbind('<Unmap>', token)


def drain_shell_layout_without_timers(root, view):
    """Process native geometry and idle work without hiding a delayed reflow."""
    import _tkinter
    import time
    flags = _tkinter.WINDOW_EVENTS | _tkinter.IDLE_EVENTS | _tkinter.DONT_WAIT
    deadline, quiet = time.monotonic() + 2, 0
    while time.monotonic() < deadline:
        pending = root.tk.dooneevent(flags)
        root.update_idletasks()
        if not pending and view.winfo_ismapped() and view.canvas.winfo_width() > 1:
            quiet += 1
            if quiet == 3:
                return
        else:
            quiet = 0
        time.sleep(.001)
    raise AssertionError('The native shell did not map and settle')


@pytest.mark.parametrize('change', ['progress', 'terminal'])
def test_shell_content_layout_completes_without_resize_timer(shell, change):
    root, view, _ = shell
    from spt_desktop.ui_state import begin_export, reduce_export
    state = begin_export('synthetic-job', '0000000000000001', '2025')
    if change == 'terminal':
        state = reduce_export(state, {'job_id': 'synthetic-job', 'type': 'terminal',
            'status': 'PARTIAL', 'percent': 90, 'output': 'synthetic-output'}, controller_active=False)
        view.render(state, active=False)
    else:
        view.render(state, active=True)
    drain_shell_layout_without_timers(root, view)
    assert view._reflow_after is None, 'Changed content is still waiting for a resize timer'
    assert int(view.canvas.itemcget(view._canvas_window, 'width')) == view.canvas.winfo_width()
    assert view.workspace.winfo_reqheight() <= float(view.canvas.cget('scrollregion').split()[3])
    assert view.progress_panel.winfo_ismapped()
    assert view.scope_npwp.get() == '0000000000000001' and view.scope_year.get() == '2025'
    assert view.result_panel.winfo_ismapped() == (change == 'terminal')


def test_duplicate_shell_configure_does_not_queue_layout(shell):
    root, view, _ = shell
    before = (view.canvas.winfo_width(), view.canvas.winfo_height(), view.canvas.cget('scrollregion'))
    for _ in range(20):
        view.event_generate('<Configure>')
        view.canvas.event_generate('<Configure>')
    drain_shell_layout_without_timers(root, view)
    assert view._reflow_after is None, 'Unchanged geometry queued a redundant reflow'
    assert (view.canvas.winfo_width(), view.canvas.winfo_height(), view.canvas.cget('scrollregion')) == before


@pytest.mark.parametrize('content_change', [False, True])
def test_shell_resize_coalesces_but_content_can_make_it_ready(shell, content_change):
    root, view, _ = shell
    root.geometry('640x560')
    drain_shell_layout_without_timers(root, view)
    pending = view._reflow_after
    assert pending is not None, 'A genuine native resize must retain coalesced work'
    assert str(root.tk.call('after', 'info', pending)[1]) == 'timer'
    if content_change:
        from spt_desktop.ui_state import begin_export
        view.render(begin_export('synthetic-job', '0000000000000001', '2025'), active=True)
        drain_shell_layout_without_timers(root, view)
        assert view._reflow_after is None, 'Explicit content invalidation did not replace delayed resizing'
        assert pending not in root.tk.splitlist(root.tk.call('after', 'info'))
        assert view.progress_title_label.winfo_ismapped()
    else:
        settle(root)
    assert view.actions_panel.winfo_y() < view.info_panel.winfo_y()


@pytest.mark.parametrize('width,height', [(540, 390), (640, 560), (900, 700), (1120, 800)])
def test_labels_wrap_without_overlapping_footer(shell, width, height):
    root, view, _ = shell
    root.geometry(f'{width}x{height}')
    settle(root)
    for widget in [view.heading, view.results_label, view.footer]:
        left = widget.winfo_rootx() - root.winfo_rootx()
        top = widget.winfo_rooty() - root.winfo_rooty()
        assert left >= 0 and top >= 0
        assert left + widget.winfo_width() <= root.winfo_width()
        assert top + widget.winfo_height() <= root.winfo_height()
    for label in (view.heading, view.results_label):
        assert label.winfo_height() >= label.winfo_reqheight()
        assert label.winfo_width() >= label.winfo_reqwidth()
    assert not [w for w in widgets(view) if w.winfo_class() == 'TEntry']


def test_progress_never_opens_output_or_restarts_indeterminate_timer(shell):
    root, view, _ = shell
    from spt_desktop.ui_state import begin_export, reduce_export
    state = begin_export('job-a', '0000000000000001', '2025')
    view.render(state, active=True)
    timers = set(root.tk.splitlist(root.tk.call('after', 'info')))
    for _ in range(20):
        view.render(state, active=True)
    assert set(root.tk.splitlist(root.tk.call('after', 'info'))) == timers
    assert str(view.bar['mode']) == 'indeterminate' and view.percent.get() == '—'
    state = reduce_export(state, {'job_id':'job-a', 'type':'progress', 'stage':'publish',
                                  'percent':99}, controller_active=True)
    view.render(state, active=True)
    assert str(view.bar['mode']) == 'determinate' and view.percent.get() == '99%'
    assert view.open_button.instate(['disabled'])
    view.set_busy(True, stopping=True)
    assert all(w.instate(['disabled']) for w in (
        view.start_button, view.stop_button, view.settings_button, *view._tool_buttons))


def _fits_scroll_viewport(view, widget):
    """Actual on-screen bounds; mapped widgets can still be below the fold."""
    top = view.canvas.winfo_rooty()
    bottom = top + view.canvas.winfo_height()
    return top <= widget.winfo_rooty() and widget.winfo_rooty() + widget.winfo_height() <= bottom


def test_compact_idle_has_primary_action_and_tools_immediately_visible(shell):
    root, view, _ = shell
    root.geometry('640x560')
    settle(root)
    assert view.actions_panel.winfo_ismapped() and view.info_panel.winfo_ismapped()
    assert view.actions_panel.winfo_y() < view.info_panel.winfo_y()
    assert _fits_scroll_viewport(view, view.start_button)
    assert all(button.winfo_ismapped() for button in view._tool_buttons)
    assert not [w for w in widgets(view) if w.winfo_class() == 'TEntry']


def test_compact_active_progress_is_visible_without_scrolling(shell):
    root, view, _ = shell
    from spt_desktop.ui_state import begin_export, reduce_export
    state = begin_export('synthetic-job', '0000000000000001', '2025')
    state = reduce_export(state, {'job_id':'synthetic-job','type':'progress','stage':'details',
        'percent':66,'processed':6,'total':9,'verified':5},controller_active=True)
    view.render(state, active=True)
    root.geometry('640x560')
    settle(root)
    assert _fits_scroll_viewport(view, view.progress_title_label)
    assert _fits_scroll_viewport(view, view.bar)
    assert view.scope_panel.winfo_ismapped()
    assert view.percent.get() == '66%'


def test_tiny_initial_window_shows_download_button_without_scroll_action(shell):
    root, view, _ = shell
    root.geometry('540x390')
    settle(root)
    assert view.start_button.winfo_ismapped()
    assert _fits_scroll_viewport(view, view.start_button)
    assert all(button.winfo_ismapped() for button in view._tool_buttons)
    assert all(button.winfo_x() + button.winfo_width() <= view.actions_panel.winfo_width()
               for button in view._tool_buttons)
    assert view.stop_button.winfo_ismapped() and view.open_button.winfo_ismapped()
    assert view.scope_panel.winfo_ismapped()


def test_compact_terminal_result_is_visible_without_manual_scroll(shell):
    root, view, _ = shell
    from spt_desktop.ui_state import begin_export, reduce_export
    state = begin_export('synthetic-job', '0000000000000001', '2025')
    view.render(state,active=True)
    state = reduce_export(state, {'job_id':'synthetic-job', 'type':'terminal',
        'status':'PARTIAL', 'percent':90, 'output':'synthetic-output'},controller_active=False)
    view.render(state,active=False)
    root.geometry('640x560')
    settle(root)
    assert view.result_panel.winfo_ismapped()
    assert _fits_scroll_viewport(view, view.result_title_label)
    assert _fits_scroll_viewport(view, view.result_status_label)


def test_attachment_progress_shows_unknown_total_without_direct_api_mode_and_preserved_spt_counters(shell):
    root, view, _ = shell
    from spt_desktop.ui_copy import copy_text, format_text
    from spt_desktop.ui_state import begin_export, reduce_export
    state = begin_export('job-a', '0000000000000001', '2025')
    state = reduce_export(state, {'job_id': 'job-a', 'type': 'progress', 'stage': 'details',
                                  'percent': 40, 'processed': 0, 'total': 2, 'verified': 0},
                          controller_active=True)
    state = reduce_export(state, {'job_id': 'job-a', 'type': 'progress', 'stage': 'details',
                                  'percent': 45, 'attachment': 'L3-B', 'attachment_done': 1,
                                  'attachment_mode': 'direct_api'}, controller_active=True)
    view.render(state, active=True)
    metrics = view.metric_text.get()
    expected_attachment = format_text('view.metric.lampiran.progress', label='L3-B', done=1,
                                      total='', mode='')
    assert expected_attachment in metrics
    assert 'API langsung' not in metrics
    assert '/' not in expected_attachment.split('halaman')[0].split(':')[-1]
    state = reduce_export(state, {'job_id': 'job-a', 'type': 'progress', 'stage': 'details',
                                  'percent': 45, 'attachment': 'L3-B', 'attachment_done': 0,
                                  'attachment_mode': 'fallback'}, controller_active=True)
    view.render(state, active=True)
    fallback = format_text('view.metric.lampiran.progress', label='L3-B', done=0, total='',
                           mode=' (' + copy_text('view.metric.lampiran.mode.fallback') + ')')
    assert fallback in view.metric_text.get()
    assert copy_text('view.metric.title.spt.diproses') in metrics
    assert format_text('view.metric.caption.processed.total',
                       caption=copy_text('view.metric.title.spt.diproses'),
                       processed=0, total=2) in metrics


def test_masa_grid_progress_uses_grid_copy_and_unknown_fallback_total(shell):
    root, view, _ = shell
    from spt_desktop.ui_copy import copy_text, format_text
    from spt_desktop.ui_state import begin_export, reduce_export

    state = begin_export('job-a', '0000000000000001', '2025')
    state = reduce_export(state, {'job_id': 'job-a', 'type': 'progress', 'stage': 'details',
                                  'percent': 45, 'attachment': 'PPN', 'attachment_done': 2,
                                  'attachment_total': 5, 'attachment_mode': 'direct_api'},
                          controller_active=True)
    view.render(state, active=True)
    expected = format_text('view.metric.masa_grid.progress', label='PPN', done=2,
                           total='/5', mode='')
    assert expected in view.metric_text.get()

    state = reduce_export(state, {'job_id': 'job-a', 'type': 'progress', 'stage': 'details',
                                  'percent': 45, 'attachment': 'PPN', 'attachment_done': 0,
                                  'attachment_mode': 'fallback'}, controller_active=True)
    view.render(state, active=True)
    fallback = format_text('view.metric.masa_grid.progress', label='PPN', done=0, total='',
                           mode=' (' + copy_text('view.metric.lampiran.mode.fallback') + ')')
    assert fallback in view.metric_text.get()
