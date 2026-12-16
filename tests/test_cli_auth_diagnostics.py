"""Synthetic CLI login diagnostics: no portal traffic or credential collection."""
import json
from types import SimpleNamespace

import pytest
from playwright.sync_api import Error, TimeoutError

import coretax
from coretax_browser import CoretaxLanguageMismatch, SEARCH_URL
from spt_desktop import diagnostics
from test_diagnostics import records


PRIVATE = 'SYNTHETIC_PRIVATE_AUTH_QUERY'


class Page:
    def __init__(self, *, visible=True, failure=None, url=SEARCH_URL):
        self.url = url
        self.visible = visible
        self.failure = failure
        self.calls = []
        self.navigations = 0

    def goto(self, url, **kwargs):
        assert url == SEARCH_URL
        assert kwargs == {'wait_until': 'domcontentloaded', 'timeout': 60000}
        self.calls.append('goto')
        self.navigations += 1
        if self.failure and self.failure[0] == 'navigation':
            raise self.failure[1]
        if self.failure and self.failure[0] == 'after_signin' and self.navigations == 2:
            raise self.failure[1]
        return SimpleNamespace(status=200)

    def locator(self, selector):
        assert selector == '#ObjectPermitNumber'
        return self

    def is_visible(self):
        if self.failure and self.failure[0] == 'probe':
            raise self.failure[1]
        return self.visible

    def bring_to_front(self):
        self.calls.append('front')
        if self.failure and self.failure[0] == 'auth':
            raise self.failure[1]

    def wait_for(self, *, state, timeout):
        assert state == 'visible'
        self.calls.append(timeout)
        if self.failure and self.failure[0] == 'readiness':
            raise self.failure[1]


@pytest.mark.parametrize('message,category', [
    ('Page.goto: net::ERR_CERT_AUTHORITY_INVALID at https://private/' + PRIVATE, 'tls'),
    ('Page.goto: net::ERR_NAME_NOT_RESOLVED at https://private/' + PRIVATE, 'dns'),
    ('Page.goto: net::ERR_PROXY_CONNECTION_FAILED at https://private/' + PRIVATE, 'proxy'),
    ('Page.goto: net::ERR_CONNECTION_RESET at https://private/' + PRIVATE, 'connection'),
    ('Page.goto: net::ERR_TIMED_OUT at https://private/' + PRIVATE, 'timeout'),
    ('Page.goto: net::ERR_ABORTED at https://private/' + PRIVATE, 'navigation_aborted'),
    ('Page.goto: net::ERR_SYNTHETIC_PRIVATE at https://private/' + PRIVATE, 'unknown'),
    ('Unexpected error: ' + PRIVATE + '\\nnet::ERR_CONNECTION_RESET', 'unknown'),
])
def test_navigation_failure_logs_only_safe_category(tmp_path, message, category):
    page = Page(failure=('navigation', Error(message)))
    with diagnostics.session(tmp_path, 'cli') as log:
        with pytest.raises(Error):
            coretax.authenticate(page, False)
        assert log.flush()
    rows = records(tmp_path)
    failure, = [r for r in rows if r['event'] == 'phase.failed']
    assert failure['phase'] == 'cli_navigation'
    assert failure['cli_navigation_attempt'] == 'initial'
    assert failure['transport_failure'] == category
    assert PRIVATE not in json.dumps(rows)
    assert 'https://private' not in json.dumps(rows)
    assert page.calls == ['goto']


@pytest.mark.parametrize('boundary,phase', [
    ('probe', 'cli_search_probe'),
    ('auth', 'cli_authentication'),
    ('readiness', 'cli_search_readiness'),
    ('after_signin', 'cli_navigation'),
])
def test_later_startup_failure_is_attributed_without_retry(tmp_path, monkeypatch, boundary, phase):
    page = Page(visible=False, failure=(boundary, TimeoutError(PRIVATE)))
    monkeypatch.setattr('builtins.input', lambda prompt: '')
    with diagnostics.session(tmp_path, 'cli') as log:
        with pytest.raises(TimeoutError):
            coretax.authenticate(page, boundary != 'after_signin')
        assert log.flush()
    rows = records(tmp_path)
    failed, = [r for r in rows if r['event'] == 'phase.failed']
    assert failed['phase'] == phase and failed['transport_failure'] == 'timeout'
    if boundary == 'after_signin':
        assert failed['cli_navigation_attempt'] == 'after_signin'
    if boundary == 'readiness':
        assert failed['cli_search_control_visible'] is False
        assert page.calls[-1] == 20000
    assert PRIVATE not in json.dumps(rows)


@pytest.mark.parametrize('mode', ['ready', 'manual', 'existing_session'])
def test_successful_startup_preserves_original_authentication_sequence(tmp_path, monkeypatch, mode):
    page = Page(visible=mode == 'ready')
    prompts = []
    monkeypatch.setattr('builtins.input', lambda prompt: prompts.append(prompt))
    with diagnostics.session(tmp_path, 'cli') as log:
        coretax.authenticate(page, mode == 'existing_session')
        assert log.flush()
    rows = records(tmp_path)
    completed = [r for r in rows if r['event'] == 'phase.completed']
    navigation = [r for r in completed if r['phase'] == 'cli_navigation']
    assert [r['cli_navigation_attempt'] for r in navigation] == (
        ['initial', 'after_signin'] if mode == 'manual' else ['initial'])
    assert all(r['cli_http_status'] == 200 for r in navigation)
    ready, = [r for r in completed if r['phase'] == 'cli_search_readiness']
    assert ready['cli_search_control_visible'] is True and ready['cli_search_route'] == 'expected_search'
    assert page.calls == {'ready': ['goto'], 'manual': ['goto', 'front', 'goto', 45000],
                          'existing_session': ['goto', 'front', 20000]}[mode]
    assert len(prompts) == int(mode == 'manual')


def test_wrong_locale_remains_refused_with_safe_route_category(tmp_path):
    page = Page(url=SEARCH_URL.replace('/id-ID/', '/en-US/') + '?token=' + PRIVATE)
    with diagnostics.session(tmp_path, 'cli') as log:
        with pytest.raises(CoretaxLanguageMismatch):
            coretax.authenticate(page, False)
        assert log.flush()
    rows = records(tmp_path)
    failure, = [r for r in rows if r['event'] == 'phase.failed']
    assert failure['phase'] == 'cli_search_readiness'
    assert failure['cli_search_route'] == 'other_search_locale'
    assert PRIVATE not in json.dumps(rows)


def test_cli_schema_refuses_arbitrary_status_route_and_text(tmp_path):
    with diagnostics.session(tmp_path, 'cli') as log:
        diagnostics.record('phase.completed', phase='cli_navigation', cli_http_status=999,
                           cli_search_route=PRIVATE, cli_navigation_attempt=PRIVATE,
                           cli_search_control_visible=PRIVATE, url=PRIVATE, message=PRIVATE)
        assert log.flush()
    rows = records(tmp_path)
    assert PRIVATE not in json.dumps(rows)
    row, = [r for r in rows if r['event'] == 'phase.completed']
    assert 'cli_http_status' not in row
