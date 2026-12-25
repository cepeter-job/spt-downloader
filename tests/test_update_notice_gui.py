"""Windows Tk notification tests; network and browser launch are stubbed."""
import tkinter as tk

import pytest

from spt_desktop import app as gui
from spt_desktop.ui_copy import copy_text
from spt_desktop import update_notice
from support_gui import Controller, button, widgets


def test_production_gui_schedules_automatic_check_on_first_event_loop(
        tmp_path, monkeypatch):
    # Use the production ownership path without creating a real worker or
    # launching a network thread. Startup must not wait for a 4-second timer.
    monkeypatch.setattr(gui, 'JobController',
                        lambda workspace, callback: Controller())
    invoked = []

    def fake_check_updates(self):
        self._update_after = None
        invoked.append('checked')

    monkeypatch.setattr(gui.App, 'check_updates', fake_check_updates)
    root = tk.Tk()
    actual_after = root.after
    scheduled = []

    def record_after(milliseconds, callback, *args):
        if getattr(callback, '__func__', None) is fake_check_updates:
            scheduled.append(milliseconds)
        return actual_after(milliseconds, callback, *args)

    try:
        monkeypatch.setattr(root, 'after', record_after)
        app = gui.App(root, tmp_path)
        assert app._owns_controller
        assert scheduled == [0]
        assert invoked == []
        root.update()
        assert invoked == ['checked']
        root.update()
        assert invoked == ['checked']
        app._dispose()
    finally:
        root.destroy()


def test_dispose_before_startup_does_not_check_for_updates(
        tmp_path, monkeypatch):
    monkeypatch.setattr(gui, 'JobController',
                        lambda workspace, callback: Controller())
    invoked = []
    monkeypatch.setattr(gui.App, 'check_updates',
                        lambda self: invoked.append('checked'))
    root = tk.Tk()
    try:
        app = gui.App(root, tmp_path)
        assert app._update_after is not None
        app._dispose()
        root.update()
        assert invoked == []
    finally:
        root.destroy()


def test_automatic_check_without_valid_build_does_not_fetch_or_open_browser(tmp_path, monkeypatch):
    notices = []
    monkeypatch.setattr(gui, 'read_build_info', lambda: None)
    def forbidden(*args, **kwargs):
        raise AssertionError('No update fetch or browser navigation without valid build identity')
    monkeypatch.setattr(update_notice, 'fetch_notice', forbidden)
    monkeypatch.setattr(gui.webbrowser, 'open', forbidden)
    monkeypatch.setattr(gui.messagebox, 'showinfo',
                        lambda title, text, **kw: notices.append(title))
    root = tk.Tk()
    try:
        app = gui.App(root, tmp_path, controller=Controller())
        root.update()
        app.check_updates()
        assert notices == []
        assert app._update_after is None and not app._update_pending
        settings = app.settings()
        root.update()
        assert 'Cek pembaruan' not in [
            str(widget.cget('text')) for widget in widgets(settings)
            if widget.winfo_class() == 'TButton']
        assert root.grab_current() is settings
        app._dispose()
    finally:
        root.destroy()


def test_close_only_closes_notice_and_update_opens_fixed_folder(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(gui.webbrowser, 'open',
                        lambda url, new=0: opened.append((url, new)) or True)
    root = tk.Tk()
    try:
        controller = Controller()
        app = gui.App(root, tmp_path, controller=controller)
        root.update()
        notice = update_notice.UpdateNotice('b' * 40, '420', 1)
        app._show_update_notice(notice)
        root.update_idletasks()
        dialog = app._update_dialog
        labels = [w.cget('text') for w in widgets(dialog) if w.winfo_class() == 'TLabel']
        controls = sorted(w.cget('text') for w in widgets(dialog)
                          if w.winfo_class() == 'TButton')
        assert labels == [copy_text('update.widget.update.tersedia')]
        assert controls == [copy_text('update.widget.close'), copy_text('update.widget.update')]
        assert root.grab_current() is None
        button(dialog, copy_text('update.widget.close')).invoke()
        assert app._update_dialog is None and not opened

        app._show_update_notice(notice)
        dialog = app._update_dialog
        button(dialog, copy_text('update.widget.update')).invoke()
        assert opened == [(gui.UPDATE_FOLDER_URL, 2)]
        assert app._update_dialog is None
        assert controller.active is False
        app._dispose()
    finally:
        root.destroy()



def test_update_notice_is_centered_on_visible_main_window(tmp_path):
    root = tk.Tk()
    try:
        app = gui.App(root, tmp_path, controller=Controller())
        root.geometry('900x620+210+135')
        root.update()
        parent = root
        notice = update_notice.UpdateNotice('b' * 40, '420', 1)
        app._show_update_notice(notice)
        root.update_idletasks()
        dialog = app._update_dialog
        assert dialog is not None and dialog.winfo_ismapped()
        parent_center_x = parent.winfo_rootx() + parent.winfo_width() / 2
        parent_center_y = parent.winfo_rooty() + parent.winfo_height() / 2
        notice_center_x = dialog.winfo_rootx() + dialog.winfo_width() / 2
        notice_center_y = dialog.winfo_rooty() + dialog.winfo_height() / 2
        # Allow small window-manager frame differences on Windows runners.
        assert abs(notice_center_x - parent_center_x) <= 16
        assert abs(notice_center_y - parent_center_y) <= 24
        button(dialog, copy_text('update.widget.close')).invoke()
        assert app._update_dialog is None
        assert root.grab_current() is None
        app._dispose()
    finally:
        root.destroy()


def test_automatic_notice_waits_for_minimized_app_to_restore(
        tmp_path, monkeypatch):
    root = tk.Tk()
    try:
        app = gui.App(root, tmp_path, controller=Controller())
        notice = update_notice.UpdateNotice('b' * 40, '420', 1)
        app._update_pending = True
        app._update_results.put(('ok', notice))
        normal_state = root.state
        monkeypatch.setattr(root, 'state', lambda: 'iconic')
        app._receive_update()
        assert app._update_dialog is None
        assert app._update_pending and app._update_results.qsize() == 1
        assert app._update_seen == set()
        assert app._update_after is not None

        root.after_cancel(app._update_after)
        monkeypatch.setattr(root, 'state', normal_state)
        app._receive_update()
        assert app._update_dialog is not None
        assert app._update_seen == {'420'}
        button(app._update_dialog, copy_text('update.widget.close')).invoke()
        app._dispose()
    finally:
        root.destroy()


def test_automatic_notice_deferred_until_active_job_finishes(tmp_path):
    root = tk.Tk()
    controller = Controller()
    try:
        app = gui.App(root, tmp_path, controller=controller)
        controller.active = True
        notice = update_notice.UpdateNotice('b' * 40, '420', 1)
        app._update_pending = True
        app._update_results.put(('ok', notice))
        app._receive_update()
        assert app._update_pending
        assert app._update_results.qsize() == 1
        assert app._update_dialog is None
        assert app._update_after is not None
        assert not app._update_seen

        root.after_cancel(app._update_after)
        controller.active = False
        app._receive_update()
        assert not app._update_pending
        assert app._update_results.empty()
        assert app._update_dialog is not None
        assert app._update_seen == {'420'}
        button(app._update_dialog, copy_text('update.widget.close')).invoke()
        app._dispose()
    finally:
        controller.active = False
        root.destroy()


@pytest.mark.parametrize('dialog_kind', ['settings', 'tools'])
def test_automatic_notice_deferred_until_idle_dialog_closed(tmp_path, dialog_kind):
    root = tk.Tk()
    try:
        app = gui.App(root, tmp_path, controller=Controller())
        root.update()
        if dialog_kind == 'settings':
            dialog = app.settings()
            close_text = copy_text('settings.widget.tutup')
        else:
            app.download_spt()
            dialog = app._tool_scope_dialog
            close_text = copy_text('tools.close')
        notice = update_notice.UpdateNotice('b' * 40, '420', 1)
        app._update_pending = True
        app._update_results.put(('ok', notice))
        app._receive_update()
        assert app._update_pending
        assert app._update_results.qsize() == 1
        assert app._update_dialog is None
        assert root.grab_current() is dialog

        root.after_cancel(app._update_after)
        button(dialog, close_text).invoke()
        app._receive_update()
        assert not app._update_pending
        assert app._update_results.empty()
        assert app._update_dialog is not None
        assert root.grab_current() is None
        button(app._update_dialog, copy_text('update.widget.close')).invoke()
        app._dispose()
    finally:
        root.destroy()


@pytest.mark.parametrize('result', [('ok', None), ('unavailable', None)])
def test_automatic_check_reschedules_next_day(tmp_path, monkeypatch, result):
    root = tk.Tk()
    try:
        app = gui.App(root, tmp_path, controller=Controller())
        app._owns_controller = True  # Exercise production scheduling without constructing a real worker.
        scheduled = []
        actual_after = root.after
        def capture_after(milliseconds, callback, *args):
            scheduled.append(milliseconds)
            return actual_after(milliseconds, callback, *args)
        monkeypatch.setattr(root, 'after', capture_after)
        app._update_pending = True
        app._update_results.put(result)
        app._receive_update()
        assert not app._update_pending
        assert scheduled == [24 * 60 * 60 * 1000]
        assert app._update_after is not None
        assert app._update_dialog is None
        app._dispose()
    finally:
        root.destroy()


@pytest.mark.parametrize(('outcome', 'factory'), [
    ('up_to_date', lambda: None),
    ('update_available', lambda: update_notice.UpdateNotice('b' * 40, '420', 1)),
    ('unavailable', lambda: update_notice.UpdateLookupError('PRIVATE URL and token')),
])
def test_update_lookup_logs_safe_outcome_and_bounded_elapsed(
        monkeypatch, outcome, factory):
    emitted = []
    monkeypatch.setattr(gui.diagnostics, 'record',
                        lambda event, **fields: emitted.append((event, fields)))
    value = factory()

    def fake_fetch(url, installed):
        assert url == update_notice.MANIFEST_URL
        assert installed == {'synthetic': True}
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(update_notice, 'fetch_notice', fake_fetch)
    state, notice = gui._fetch_update_with_logging({'synthetic': True})
    assert (state, notice) == (('unavailable', None) if outcome == 'unavailable'
                               else ('ok', value))
    assert len(emitted) == 1
    event, fields = emitted[0]
    assert event == 'update.check'
    assert fields['update_check_result'] == outcome
    assert fields['update_check_trigger'] == 'automatic'
    assert type(fields['duration_ms']) is float
    assert fields['duration_ms'] >= 0
    assert set(fields) == {'duration_ms', 'update_check_result', 'update_check_trigger'}
    assert 'PRIVATE' not in str(fields)


def test_check_updates_logs_invalid_build_and_throttles_active_deferrals(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(gui.diagnostics, 'record',
                        lambda event, **kw: events.append((event, kw)))
    monkeypatch.setattr(gui, 'read_build_info', lambda: None)
    monkeypatch.setattr(gui.messagebox, 'showinfo', lambda *args, **kwargs: None)
    controller = Controller()
    root = tk.Tk()
    try:
        app = gui.App(root, tmp_path, controller=controller)
        controller.active = True
        app.check_updates()
        assert events[-1] == ('update.check', {'update_check_result': 'deferred_active',
                                              'update_check_trigger': 'automatic'})
        root.after_cancel(app._update_after)
        app.check_updates()
        assert len(events) == 1
        root.after_cancel(app._update_after)
        controller.active = False
        app.check_updates()
        assert events[-1] == ('update.check', {'update_check_result': 'invalid_build',
                                              'update_check_trigger': 'automatic'})
        assert app._update_after is None and not app._update_pending
        app._dispose()
    finally:
        controller.active = False
        root.destroy()


def test_update_notice_deferral_logs_once_until_presented(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(gui.diagnostics, 'record',
                        lambda event, **kw: events.append((event, kw)))
    root = tk.Tk()
    controller = Controller()
    try:
        app = gui.App(root, tmp_path, controller=controller)
        notice = update_notice.UpdateNotice('b' * 40, '420', 1)
        app._update_pending = True
        app._update_results.put(('ok', notice))
        controller.active = True
        app._receive_update()
        assert events == [('update.check', {'update_check_result': 'notice_deferred',
                                             'update_check_trigger': 'automatic'})]
        root.after_cancel(app._update_after)
        app._receive_update()
        assert len(events) == 1
        root.after_cancel(app._update_after)
        controller.active = False
        app._receive_update()
        assert app._update_dialog is not None
        assert not app._update_notice_deferred_logged
        button(app._update_dialog, copy_text('update.widget.close')).invoke()
        app._dispose()
    finally:
        controller.active = False
        root.destroy()
