"""Synthetic Edge filter bootstrap actionability and privacy regressions."""
import json
import time

import pytest

from coretax_mpn_browser import collect_mpn
from coretax_mpn_ui import AccountingUI, ZERO_DROPDOWN
from spt_desktop import diagnostics
from support_isolated_browser import browser as browser
from test_diagnostics import records
from test_mpn import scope_run
from test_mpn_capture_browser import portal


@pytest.mark.parametrize('case,expected,complete,clicks', [
    ('already_selected', 'already_selected', True, 2),
    ('delayed_disabled', 'disabled', True, 4),
    ('delayed_overlay', 'loading_overlay', True, 4),
    ('obstructed', 'intercepted', False, 0),
    ('disabled', 'disabled', False, 0),
    ('stall', 'renderer_delay_suspected', True, 4),
])
def test_filter_bootstrap(browser, tmp_path, monkeypatch, case, expected, complete, clicks):
    original = AccountingUI._dropdown
    original_probe = AccountingUI._filter_probe

    def dropdown(self, selector, caption):
        if selector == ZERO_DROPDOWN:
            self.page.locator(selector).evaluate("""(el, kind) => {
                const button = el.querySelector('.p-dropdown-trigger');
                if (kind === 'already_selected') {
                    button.disabled = true;
                    return;
                }
                el.querySelector('.p-dropdown-label').textContent = 'Yes';
                if (kind === 'delayed_disabled' || kind === 'disabled') {
                    button.disabled = true;
                    if (kind === 'delayed_disabled') setTimeout(()=>button.disabled=false, 1300);
                }
                if (kind === 'delayed_overlay' || kind === 'obstructed') {
                    const overlay = document.createElement('div');
                    overlay.className = kind === 'delayed_overlay' ? 'p-blockui' : 'synthetic-private-overlay';
                    overlay.style.cssText = 'position:fixed;inset:0;z-index:99999;background:transparent';
                    document.body.append(overlay);
                    if (kind === 'delayed_overlay') setTimeout(()=>overlay.remove(), 1300);
                }
            }""", case)
            if not complete:
                self.preparation_deadline = time.monotonic() + 2.5
        return original(self, selector, caption)

    def probe(self, locator, deadline):
        state, renderer, residual = original_probe(self, locator, deadline)
        if case == 'stall':
            residual = 1500
        return state, renderer, residual

    monkeypatch.setattr(AccountingUI, '_dropdown', dropdown)
    monkeypatch.setattr(AccountingUI, '_filter_probe', probe)
    (tmp_path / 'job').mkdir()
    root = tmp_path / 'diag'
    with portal(browser, monkeypatch) as (page, metrics):
        run = scope_run()
        with diagnostics.session(root, 'worker') as log:
            collect_mpn(page, run, tmp_path / 'job')
            assert log.flush()
        assert run['complete'] is complete
        assert run['mpn']['status'] == ('COMPLETE' if complete else 'PARTIAL')
        assert page.evaluate('window.syntheticDropdownClicks') == clicks
        assert len(metrics['detail']) == (1 if complete else 0)
        assert metrics['unknown'] == 0
        if not complete:
            assert not run['mpn']['evidence']
    events = [e for e in records(root) if e['event'] == 'mpn.filter_actionability']
    zero = [e for e in events if e['mpn_filter_control'] == 'zero_value']
    states = [e['mpn_filter_action_state'] for e in zero]
    assert expected in states
    assert states[-1] == ('already_selected' if case == 'already_selected'
                           else 'selected' if complete else 'refused')
    if complete:
        assert {e['mpn_filter_control'] for e in events} == {'zero_value', 'cancelled', 'debit_credit'}
    assert 'synthetic-private-overlay' not in json.dumps(events)
    assert all(not {'selector', 'url', 'message', 'body'} & e.keys() for e in events)


def test_filter_diagnostics_drop_unreviewed_values(tmp_path):
    secret = 'SYNTHETIC_PRIVATE_CAPTION'
    with diagnostics.session(tmp_path, 'worker') as log:
        diagnostics.record('mpn.filter_actionability', mpn_filter_control=secret,
                           mpn_filter_step=secret, mpn_filter_action_state=secret,
                           mpn_filter_renderer_ms=secret, mpn_filter_residual_ms=-1,
                           selector=secret)
        assert log.flush()
    event, = [e for e in records(tmp_path) if e['event'] == 'mpn.filter_actionability']
    assert not any(k.startswith('mpn_filter_') for k in event)
    assert secret not in json.dumps(event)
