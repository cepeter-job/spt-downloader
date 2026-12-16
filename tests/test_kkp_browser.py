"""Exercise KKP case and iframe binding with a fully synthetic routed Edge frame."""
import json

import pytest

from support_isolated_browser import browser as browser, context as context
from spt_desktop import kkp_browser
from spt_desktop.kkp_browser import WorkingPaperPage
from spt_desktop.kkp_plan import KkpRefused


_CASE = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
         'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
_FRAME = ('https://coretax.intranet.pajak.go.id/case-components-working-paper/id-ID/'
          'working-paper/closing-conference/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
          '?componentId=cccccccc-cccc-cccc-cccc-cccccccccccc')
_HOST = ('<csm-case-pinned-components><iframe class="connector-iframe" src="{frame}" '
         'componentrecordid="cccccccc-cccc-cccc-cccc-cccccccccccc"></iframe></csm-case-pinned-components>')
_COMPONENT = '''
<style>p-table {display:block} [hidden]{display:none!important}</style>
<button id="createWorkingPaper">Buat Kertas Kerja</button>
<p-table class="ct-ovw-custom-table">
  <table><thead><tr><th></th><th>Proses Bisnis</th></tr></thead><tbody></tbody></table>
</p-table>
<script>
const list = document.querySelector('p-table');
const open = document.querySelector('button');
window.clicks = 0;
open.addEventListener('click', () => { window.clicks++; });
</script>
'''


def _serve(context, frame=_FRAME, component=_COMPONENT):
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=frame) if route.request.url == _CASE else component
    )) if route.request.url in (_CASE, frame) else route.abort())


def test_binding_records_load_steps_and_never_clicks(context, monkeypatch):
    events = []
    monkeypatch.setattr(kkp_browser.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    _serve(context)
    portal = WorkingPaperPage(context.new_page(), _CASE, lambda: None)
    assert portal.frame_url == _FRAME
    profile = portal.guard()
    assert set(profile) == {'kkp_guard_route_ms', 'kkp_guard_frame_ms', 'kkp_guard_rpc_ms',
                            'kkp_guard_renderer_ms', 'kkp_guard_residual_ms'}
    assert all(value >= 0 for value in profile.values())
    assert profile['kkp_guard_residual_ms'] == max(
        0, profile['kkp_guard_rpc_ms'] - profile['kkp_guard_renderer_ms'])
    timings = [fields for event, fields in events if event == 'kkp.load_timing']
    assert [fields['kkp_load_step'] for fields in timings] == ['navigation', 'frame', 'open_button', 'network_idle']
    assert all(fields['duration_ms'] >= 0 for fields in timings)
    assert portal.frame.evaluate('window.clicks') == 0


def test_even_reviewed_frame_type_is_refused_when_it_points_to_another_case(context):
    _serve(context, frame=_FRAME.replace('aaaaaaaa', 'bbbbbbbb', 1))
    with pytest.raises(KkpRefused, match='case_binding'):
        WorkingPaperPage(context.new_page(), _CASE, lambda: None)


def test_deletion_binding_can_read_closed_case_grid_without_create_action(context, monkeypatch):
    events = []
    monkeypatch.setattr(kkp_browser.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    _serve(context, component=f'<cswp-wp-overview>{_COMPONENT}<script>open.remove();</script></cswp-wp-overview>')
    portal = WorkingPaperPage(context.new_page(), _CASE, lambda: None, deletion=True)
    portal.guard()
    assert portal.frame.locator('button').count() == 0
    steps = [fields['kkp_load_step'] for event, fields in events if event == 'kkp.load_timing']
    assert steps == ['navigation', 'frame', 'delete_grid', 'network_idle']


@pytest.mark.parametrize(('page_changes', 'refusal'), [
    ("open.hidden = true; setTimeout(() => { open.hidden = false; }, 450);", None),
    ("open.type = 'button';", None),
    ("open.type = 'button'; open.id = 'renderedCreateAction';", None),
    ("open.type = 'button'; open.setAttribute('aria-label', 'Create');", None),
    ("open.remove();", 'open_button_missing'),
    ("open.remove(); list.hidden = true;", 'open_button_grid_missing'),
    ("open.textContent = 'Other action';", 'open_button_signature'),
    ("open.id = 'otherAction';", 'open_button_signature'),
    ("open.type = 'button'; open.id = 'otherAction'; list.hidden = true;", 'open_button_signature'),
    ("open.type = 'button'; open.id = 'otherAction'; "
     "const wrapper = document.createElement('form'); open.before(wrapper); wrapper.append(open);",
     'open_button_signature'),
    ("open.hidden = true;", 'open_button_unavailable'),
    ("open.disabled = true;", 'open_button_unavailable'),
    ("open.after(open.cloneNode(true));", 'open_button_ambiguous'),
    ("const other = open.cloneNode(true); other.type = 'button'; other.id = 'alternate'; open.after(other);",
     'open_button_ambiguous'),
])
def test_list_waits_only_for_the_exact_owned_create_button(context, monkeypatch, page_changes, refusal):
    monkeypatch.setattr(kkp_browser, '_OPEN_BUTTON_READY_SECONDS', 1.5)
    page = context.new_page()
    _serve(context, component=f'{_COMPONENT}<script>{page_changes}</script>')
    if refusal:
        with pytest.raises(KkpRefused, match=refusal):
            WorkingPaperPage(page, _CASE, lambda: None)
    else:
        WorkingPaperPage(page, _CASE, lambda: None).guard()
    assert page.frame(url=_FRAME).evaluate('window.clicks') == 0


def test_guard_refuses_a_replaced_iframe_or_changed_case_route(context):
    _serve(context)
    page = context.new_page()
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    page.evaluate("""() => {
        const host = document.querySelector('iframe.connector-iframe');
        host.after(host.cloneNode(true));
    }""")
    with pytest.raises(KkpRefused, match='frame_changed'):
        portal.guard()
    page.evaluate("() => history.pushState(null, '', '/case-management/id-ID/other')")
    with pytest.raises(KkpRefused, match='route_changed'):
        portal.guard()


def test_stop_before_navigation_never_loads_the_case(context):
    _serve(context)
    page = context.new_page()

    def stop():
        raise KkpRefused('stopped')

    with pytest.raises(KkpRefused, match='stopped'):
        WorkingPaperPage(page, _CASE, stop)
    assert page.url == 'about:blank'


def test_guard_rpc_timings_are_emitted_on_existing_api_profile_event(context, tmp_path):
    from spt_desktop.kkp_api import KkpApi

    _serve(context)
    portal = WorkingPaperPage(context.new_page(), _CASE, lambda: None)
    api = KkpApi(portal, lambda: None, _CASE.rsplit('/', 1)[-1])
    with kkp_browser.diagnostics.session(tmp_path, 'worker', level='INFO') as log:
        api._guard('list', 'guard_before')
        assert log.flush()
    data = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    event, = [row for line in data.splitlines() if (row := json.loads(line))['event'] == 'kkp.profile']
    assert event['kkp_api_route'] == 'list' and event['kkp_profile_step'] == 'guard_before'
    assert all(event[key] >= 0 for key in ('kkp_guard_route_ms', 'kkp_guard_frame_ms', 'kkp_guard_rpc_ms',
                                          'kkp_guard_renderer_ms', 'kkp_guard_residual_ms'))
    assert _CASE not in data and _FRAME not in data
    assert portal.frame.evaluate('window.clicks') == 0


def test_combined_handle_rpc_read_only_prototype_refuses_changed_binding(context):
    """Synthetic feasibility only; production transport remains the reviewed iframe call."""
    reads = []

    def route(request):
        reads.append(request.request.method)
        request.fulfill(content_type='application/json', body='{"synthetic":true}')

    _serve(context)
    context.route('**/synthetic-kkp-read', route)
    page = context.new_page()
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    script = (
        'async (frame, args) => {'
        f'const binding = ({kkp_browser._FRAME_BINDING}); '
        'const guard = () => location.href === args.caseUrl && binding(frame, args.frameUrl) '
        '&& frame.contentWindow.location.href === args.frameUrl; '
        'if (!guard()) return {bound:false}; '
        'const response = await frame.contentWindow.fetch("/synthetic-kkp-read"); '
        'const payload = await response.json(); '
        'return guard() ? {bound:true, payload} : {bound:false}; }'
    )
    args = {'caseUrl': _CASE, 'frameUrl': _FRAME}
    assert portal.frame_element.evaluate(script, args) == {'bound': True, 'payload': {'synthetic': True}}
    assert reads == ['GET']
    page.evaluate("() => { const host = document.querySelector('iframe'); host.after(host.cloneNode(true)); }")
    assert portal.frame_element.evaluate(script, args) == {'bound': False}
    assert reads == ['GET']
    page.evaluate("() => { document.querySelectorAll('iframe')[1].remove(); }")
    page.evaluate("() => history.pushState(null, '', '/case-management/id-ID/other')")
    assert portal.frame_element.evaluate(script, args) == {'bound': False}
    assert reads == ['GET']


@pytest.mark.parametrize('route', ['case', 'list', 'reference', 'period', 'context', 'create', 'delete'])
@pytest.mark.parametrize('setting', [None, '1'])
def test_combined_read_pilot_preserves_reviewed_request_and_keeps_writes_legacy(context, monkeypatch, route, setting):
    from spt_desktop import kkp_api

    captured = []
    _serve(context)
    method, path = kkp_api._ROUTES[route]
    def respond(request):
        req = request.request
        captured.append((req.method, req.post_data, req.headers))
        request.fulfill(content_type='application/json', body='{"IsSuccessful":true,"Payload":[]}')
    context.route('https://coretax.intranet.pajak.go.id' + path, respond)
    portal = WorkingPaperPage(context.new_page(), _CASE, lambda: None)
    portal.frame.evaluate("""() => {
        sessionStorage.setItem('cats-angular-clientuser:synthetic', JSON.stringify(
            {token_type:'Bearer', access_token:'synthetic-token', expires_at:4102444800}));
        document.cookie = 'selectedLanguage=id-ID';
    }""")
    monkeypatch.setenv('SPT_KKP_COMBINED_READ_RPC', '0')
    legacy = kkp_api.KkpApi(portal, lambda: None, _CASE.rsplit('/', 1)[-1])
    body = {'Synthetic': 'body'} if method == 'POST' else None
    expected = legacy._call(route, body)
    if setting is None:
        monkeypatch.delenv('SPT_KKP_COMBINED_READ_RPC', raising=False)
    else:
        monkeypatch.setenv('SPT_KKP_COMBINED_READ_RPC', setting)
    pilot = kkp_api.KkpApi(portal, lambda: None, _CASE.rsplit('/', 1)[-1])
    assert not legacy._combined_reads and pilot._combined_reads
    calls = []
    original = portal.evaluate_read
    monkeypatch.setattr(portal, 'evaluate_read', lambda *args: (calls.append(True), original(*args))[1])
    assert pilot._call(route, body) == expected == ('ok', 200, {'IsSuccessful': True, 'Payload': []})
    assert len(captured) == 2
    first, second = captured
    assert first[:2] == second[:2]
    for header in ('authorization', 'request_from', 'languageid', 'x-dgt-code', 'referer', 'origin'):
        assert first[2].get(header) == second[2].get(header)
    assert first[2]['request_from'] == _FRAME
    assert len(calls) == int(route in kkp_api._COMBINED_READ_ROUTES)


@pytest.mark.parametrize('scenario', ['duplicate_before', 'route_before', 'duplicate_after', 'route_after',
                                      'token_missing', 'stop_before', 'stop_after'])
def test_combined_read_refuses_changed_binding_and_stop(context, monkeypatch, scenario):
    from spt_desktop import kkp_api

    _serve(context)
    page = context.new_page()
    stopped = False
    def cancel():
        if stopped:
            raise KkpRefused('stopped')
    portal = WorkingPaperPage(page, _CASE, cancel)
    if scenario != 'token_missing':
        portal.frame.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
            JSON.stringify({token_type:'Bearer', access_token:'synthetic-token', expires_at:4102444800}))""")
    # Use a synthetic in-frame fetch stub to make the change happen inside the
    # same RPC, deterministically, before the post-read guard.
    portal.frame.evaluate("""scenario => {
        window.reads = 0;
        window.fetch = async () => {
            window.reads++;
            if (scenario === 'duplicate_after') {
                const host = frameElement;
                host.after(host.cloneNode(true));
            }
            if (scenario === 'route_after') parent.history.pushState(null, '', '/changed');
            return Response.json({IsSuccessful:true, Payload:[]});
        };
    }""", scenario)
    if scenario == 'duplicate_before':
        page.evaluate("() => { const host = document.querySelector('iframe'); host.after(host.cloneNode(true)); }")
    if scenario == 'route_before':
        page.evaluate("() => history.pushState(null, '', '/changed')")
    if scenario == 'stop_before':
        stopped = True
    if scenario == 'stop_after':
        original = portal.frame_element.evaluate
        def evaluate(*args, **kwargs):
            nonlocal stopped
            value = original(*args, **kwargs)
            stopped = True
            return value
        monkeypatch.setattr(portal.frame_element, 'evaluate', evaluate)
    monkeypatch.setenv('SPT_KKP_COMBINED_READ_RPC', '1')
    api = kkp_api.KkpApi(portal, cancel, _CASE.rsplit('/', 1)[-1])
    reason = ('route_changed' if scenario.startswith('route') else 'frame_changed'
              if scenario.startswith('duplicate') else 'api_token' if scenario == 'token_missing' else 'stopped')
    with pytest.raises(KkpRefused, match=f'^{reason}$'):
        api.list_rows()
    assert portal.frame.evaluate('window.reads') == int(scenario.endswith('after'))
    assert not api.dispatch_attempted


@pytest.mark.parametrize(('scenario', 'retry', 'expected_reads', 'reason'), [
    ('timeout_once', True, 2, None),
    ('timeout_once', False, 1, 'api_unavailable'),
    ('timeout_twice', True, 2, 'api_unavailable'),
    ('transport', True, 1, 'api_unavailable'),
    ('token_expired', True, 0, 'api_token'),
])
def test_combined_read_pilot_preserves_bounded_list_retry(context, monkeypatch, scenario, retry, expected_reads, reason):
    from spt_desktop import kkp_api

    _serve(context)
    portal = WorkingPaperPage(context.new_page(), _CASE, lambda: None)
    portal.frame.evaluate("""scenario => {
        sessionStorage.setItem('cats-angular-clientuser:synthetic', JSON.stringify({
            token_type:'Bearer', access_token:'synthetic-token',
            expires_at:scenario === 'token_expired' ? 1 : 4102444800}));
        window.reads = 0;
        window.fetch = async (path, {signal}) => {
            window.reads++;
            if (scenario === 'transport') throw new TypeError('Synthetic transport failure');
            if (scenario === 'timeout_twice' || (scenario === 'timeout_once' && window.reads === 1)) {
                return new Promise((_, reject) =>
                    signal.addEventListener('abort', () => reject(signal.reason), {once:true}));
            }
            return Response.json({IsSuccessful:true, Payload:[]});
        };
    }""", scenario)
    monkeypatch.setenv('SPT_KKP_COMBINED_READ_RPC', '1')
    monkeypatch.setattr(kkp_api, '_CALL_MS', 20)
    api = kkp_api.KkpApi(portal, lambda: None, _CASE.rsplit('/', 1)[-1])
    if reason:
        with pytest.raises(KkpRefused, match=f'^{reason}$'):
            api.list_rows(retry_timeout=retry)
    else:
        assert not api.list_rows(retry_timeout=retry)
    assert portal.frame.evaluate('window.reads') == expected_reads
    assert not api.dispatch_attempted
