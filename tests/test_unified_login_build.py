"""Source/frozen acceptance uses observed origin-free controls and account forwarding."""
import json
import pytest
from build_desktop import validate_report
from support_build_reports import report


@pytest.mark.parametrize('value', [None, {}, {'credential_origin': 'coretax'},
    {'origin_selector_present': True, 'credential_origin': 'satu', 'account_forwarded': True},
    {'origin_selector_present': False, 'credential_origin': 'satu', 'account_forwarded': False}])
def test_frozen_gate_requires_real_origin_free_and_account_forwarding_evidence(value):
    data = report()
    validate_report(data)
    data['automatic_login_controls'] = value
    with pytest.raises(RuntimeError, match='self-test'):
        validate_report(data)


def test_source_selftest_observes_removed_origin_and_forwarded_account(tmp_path):
    from spt_gui import self_test
    path = tmp_path / 'automatic-login.json'
    assert self_test(path) == 0
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data.get('automatic_login_controls') == {
        'origin_selector_present': False, 'credential_origin': 'satu', 'account_forwarded': True}
    assert data['credentials_accessed'] is False and data['live_scrape'] is False


def test_self_test_collects_tk_cycles_before_diagnostics_sink(tmp_path, monkeypatch):
    import spt_gui
    from spt_gui import self_test

    events = []
    original_collect = spt_gui.gc.collect

    def collect(*args, **kwargs):
        events.append('gc')
        return original_collect(*args, **kwargs)

    original_diagnostics_self_test = spt_gui.diagnostics.self_test

    def diagnostics_self_test(root):
        events.append('diagnostics')
        return original_diagnostics_self_test(root)

    monkeypatch.setattr(spt_gui.gc, 'collect', collect)
    monkeypatch.setattr(spt_gui.diagnostics, 'self_test', diagnostics_self_test)

    assert self_test(tmp_path / 'cleanup.json') == 0
    diagnostics_index = events.index('diagnostics')
    assert 'gc' in events[:diagnostics_index]


def test_selftest_rejects_gui_that_drops_selected_account(tmp_path, monkeypatch):
    from spt_gui import App, self_test
    original = App.start
    def drop_account(app):
        app.preferences['identifier'] = ''
        return original(app)
    monkeypatch.setattr(App, 'start', drop_account)
    with pytest.raises(AssertionError):
        self_test(tmp_path / 'must-not-pass.json')
    assert not (tmp_path / 'must-not-pass.json').exists()


@pytest.mark.parametrize('fails', [False, True])
def test_self_test_finalizes_tk_variables_on_the_calling_thread(tmp_path, monkeypatch, fails):
    import tkinter as tk
    import weakref
    from spt_gui import App, self_test
    created = []
    original_string = tk.StringVar
    class TrackedStringVar(original_string):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(weakref.ref(self))
    monkeypatch.setattr(tk, 'StringVar', TrackedStringVar)
    if fails:
        original_start = App.start
        def drop_account(app):
            app.preferences['identifier'] = ''
            return original_start(app)
        monkeypatch.setattr(App, 'start', drop_account)
        with pytest.raises(AssertionError):
            self_test(tmp_path / 'must-not-pass.json')
    else:
        assert self_test(tmp_path / 'cleanup.json') == 0
    assert created and all(ref() is None for ref in created)
