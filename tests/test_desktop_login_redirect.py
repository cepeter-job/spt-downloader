"""Normal download redirects use only routed synthetic pages and credentials."""
from contextlib import nullcontext
import json
from types import SimpleNamespace

import pytest
from spt_desktop import auth, diagnostics, my_cases
from spt_desktop.controller import parse_event
from spt_desktop.credentials import Login
from support_login_browser import browser as browser
from support_login_redirect import SATU, ACCOUNT, SECRET, ENTRY, Engine


def run_download_login(browser, tmp_path, monkeypatch, *, mode='success', entry=ENTRY):
    engine = Engine(browser, mode, entry)
    monkeypatch.setattr(auth, 'SEARCH_URL', entry)
    reads, messages = [], []
    def saved(origin):
        reads.append(origin)
        if mode == 'missing':
            return None
        if mode == 'error':
            raise RuntimeError(SECRET + ' cookie=SYNTHETIC_COOKIE_ONLY')
        return Login('OTHER_SYNTHETIC_ACCOUNT' if mode == 'account' else ACCOUNT, SECRET)
    monkeypatch.setattr(auth, 'read_login', saved)
    if mode in ('reject', 'stalled'):
        wait = auth._wait_ready
        monkeypatch.setattr(auth, '_wait_ready', lambda page, deadline, cancel, emit=None:
            wait(page, auth.time.monotonic() + 0.2, cancel, emit=emit))
    if mode == 'stalled':
        # Only this case tests a pre-form timeout. Rejection must reach the
        # inspected form and submit once before its short verification window.
        login_ready = auth._wait_login_ready
        monkeypatch.setattr(auth, '_wait_login_ready', lambda page, origin, cancel, timeout, observe:
            login_ready(page, origin, cancel, 0.2, observe))
    def cancel():
        if mode == 'cancelled' and engine.contexts and engine.contexts[-1].page.waits:
            from coretax_browser import CaptureCancelled
            raise CaptureCancelled('synthetic stop')
    root = tmp_path / 'diagnostics'
    with diagnostics.session(root, 'worker', job_id='synthetic-download-login') as log:
        try:
            context, page = auth.authenticate_owned(engine, tmp_path / 'profile', 'msedge', False,
                lambda *args: messages.append(args), cancel, manual_timeout=0, account=ACCOUNT)
        except auth.AuthBlocked as error:
            ready, message = False, str(error)
        else:
            try:
                ready, message = auth.authenticated(page), ''
            finally:
                context.close()
        finally:
            assert all(context.closed for context in engine.contexts)
            assert engine.unknown == []
            assert log.flush()
    text = '\n'.join(p.read_text(encoding='utf-8') for p in (root / 'logs').glob('*.jsonl'))
    for forbidden in (ACCOUNT, SECRET, 'SYNTHETIC_CSRF_ONLY', 'SYNTHETIC_TOKEN_ONLY',
                      'SYNTHETIC_COOKIE_ONLY', SATU, auth.CORETAX_ORIGIN, 'cookie='):
        assert forbidden not in text and forbidden not in message and forbidden not in repr(messages)
    assert all(row.get('operation') != 'login_check' for row in map(json.loads, text.splitlines()))
    return ready, message, engine, reads, messages


@pytest.mark.parametrize('entry', [ENTRY, auth.SEARCH_URL])
def test_download_waits_for_real_satu_redirect_before_one_login(browser, tmp_path, monkeypatch, entry):
    ready, message, engine, reads, messages = run_download_login(browser, tmp_path, monkeypatch, entry=entry)
    assert ready and reads == [SATU] and len(engine.posts) == 1
    assert 'username=SYNTHETIC_ACCOUNT' in engine.posts[0]
    assert not messages


@pytest.mark.parametrize('mode,read_count,post_count', [
    ('challenge', 0, 0), ('unsafe', 0, 0), ('stalled', 0, 0), ('sso', 0, 0),
    ('missing', 1, 0), ('account', 1, 0), ('error', 1, 0), ('reject', 1, 1),
])
def test_download_redirect_failure_never_retries_or_leaks_credentials(browser, tmp_path, monkeypatch, mode, read_count, post_count):
    ready, message, engine, reads, messages = run_download_login(browser, tmp_path, monkeypatch, mode=mode)
    assert not ready and len(reads) == read_count and len(engine.posts) == post_count
    assert 'password salah' not in message.lower()
    if mode != 'sso':
        assert any(kind == 'login_required' for kind, _ in messages)


def test_stop_during_download_redirect_wait_never_reads_credential(browser, tmp_path, monkeypatch):
    from coretax_browser import CaptureCancelled
    with pytest.raises(CaptureCancelled):
        run_download_login(browser, tmp_path, monkeypatch, mode='cancelled')


def test_case_refresh_reports_authorize_500_during_manual_login(browser, tmp_path, monkeypatch):
    authorize = auth.CORETAX_ORIGIN + '/identityprovider/connect/authorize?state=SYNTHETIC_STATE'
    requests, events = [], []
    wait_ready = auth._wait_ready
    monkeypatch.setattr(auth, '_wait_ready', lambda page, deadline, cancel, emit=None:
                        wait_ready(page, auth.time.monotonic() + 1, cancel, emit=emit))
    monkeypatch.setattr(my_cases, '_read_live', lambda *args, **kwargs: pytest.fail('case grid read'))

    with browser.new_context() as context:
        page = context.new_page()

        def route(request_route):
            url = request_route.request.url
            if request_route.request.is_navigation_request() or request_route.request.method != 'GET':
                requests.append((request_route.request.method, url))
            if url == auth.SEARCH_URL:
                request_route.fulfill(body='<main>Synthetic search shell</main>', content_type='text/html')
            elif url == authorize:
                request_route.fulfill(status=500, body='<main>Synthetic server error</main>', content_type='text/html')
            else:
                request_route.abort('blockedbyclient')

        context.route('**/*', route)
        engine = SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context)

        def emit(event):
            events.append(event)
            if event['type'] == 'login_required':
                page.goto(authorize)

        def playwright_factory():
            return nullcontext(SimpleNamespace(chromium=engine))

        with diagnostics.session(tmp_path, 'worker') as log:
            code = my_cases.run_my_cases({'account': ''}, tmp_path, 'synthetic-cases',
                                        'msedge', False, emit, lambda: None, playwright_factory)
            assert log.flush()

    assert code == 3
    assert [event['type'] for event in events] == ['login_required', 'terminal']
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message_code'] == 'my_cases.auth_http_500'
    assert parse_event(json.dumps(events[-1]), 'synthetic-cases', 'my_cases') == events[-1]
    assert requests == [('GET', auth.SEARCH_URL), ('GET', authorize)]
    assert not (tmp_path / 'jobs').exists()
    log_text = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('*.jsonl'))
    assert any(row.get('reason') == 'coretax_authorize_http_500' for row in map(json.loads, log_text.splitlines()))
    assert 'SYNTHETIC_STATE' not in log_text
