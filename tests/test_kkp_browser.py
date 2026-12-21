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
    monkeypatch.setenv('SPT_KKP_COMBINED_WRITE_RPC', '0')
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
    ('transport_once', True, 2, None),
    ('transport_once', False, 1, 'api_unavailable'),
    ('transport_twice', True, 2, 'api_unavailable'),
    ('transport_then_timeout', True, 2, 'api_unavailable'),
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
            if (scenario === 'transport_twice' || (scenario.startsWith('transport_') && window.reads === 1))
                throw new TypeError('Synthetic transport failure');
            if (scenario === 'timeout_twice' || (scenario === 'timeout_once' && window.reads === 1) ||
                (scenario === 'transport_then_timeout' && window.reads === 2)) {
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
            api.list_rows(retry_pre_dispatch=retry)
    else:
        assert not api.list_rows(retry_pre_dispatch=retry)
    assert portal.frame.evaluate('window.reads') == expected_reads
    assert not api.dispatch_attempted


def _write_pilot_portal(context, monkeypatch, cancel=lambda: None):
    from spt_desktop import kkp_api

    # Exercise the production default, not an explicit pilot opt-in.
    monkeypatch.delenv('SPT_KKP_COMBINED_WRITE_RPC', raising=False)
    monkeypatch.delenv('SPT_KKP_COMBINED_READ_RPC', raising=False)
    _serve(context)
    portal = WorkingPaperPage(context.new_page(), _CASE, cancel)
    portal.frame.evaluate("""() => {
        sessionStorage.setItem('cats-angular-clientuser:synthetic', JSON.stringify(
            {token_type:'Bearer', access_token:'synthetic-token', expires_at:4102444800}));
        document.cookie = 'selectedLanguage=id-ID';
    }""")
    return portal, kkp_api.KkpApi(portal, cancel, _CASE.rsplit('/', 1)[-1])


@pytest.mark.parametrize('route', ['context', 'create', 'delete'])
@pytest.mark.parametrize(('status', 'document', 'expected'), [
    (200, {'IsSuccessful': True}, 'ok'),
    (200, {'IsSuccessful': False}, 'rejected'),
    (400, {'IsSuccessful': False}, 'http_error'),
    (502, {'IsSuccessful': False}, 'http_error'),
    (200, {'IsSuccessful': 'false'}, 'malformed'),
])
def test_combined_write_matches_legacy_http_contract(context, monkeypatch, route, status, document, expected):
    from spt_desktop import kkp_api

    portal, pilot = _write_pilot_portal(context, monkeypatch)
    captured, events = [], []
    method, path = kkp_api._ROUTES[route]

    def respond(request):
        req = request.request
        captured.append((req.method, req.post_data, req.headers))
        request.fulfill(status=status, content_type='application/json', body=json.dumps(document))

    context.route('https://coretax.intranet.pajak.go.id' + path, respond)
    monkeypatch.setattr(kkp_api.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    body = {'Synthetic': 'fixture'}
    assert pilot._call(route, body) == (expected, status, document)
    assert len(captured) == 1
    monkeypatch.setenv('SPT_KKP_COMBINED_WRITE_RPC', '0')
    legacy = kkp_api.KkpApi(portal, lambda: None, pilot.case_id)
    assert legacy._call(route, body) == (expected, status, document)
    assert len(captured) == 2
    first, second = captured
    assert first[:2] == second[:2] == (method, json.dumps(body, separators=(',', ':')))
    for header in ('authorization', 'request_from', 'languageid', 'x-dgt-code', 'referer', 'origin'):
        assert first[2].get(header) == second[2].get(header)
    assert first[2]['request_from'] == _FRAME
    assert [fields['kkp_rpc_mode'] for event, fields in events if event == 'kkp.api_call'] == [
        'combined_write', 'legacy']
    assert [fields['kkp_profile_step'] for event, fields in events if event == 'kkp.profile'
            and fields['kkp_profile_step'].startswith('guard_')] == ['guard_before', 'guard_after']


@pytest.mark.parametrize(('scenario', 'reason', 'writes', 'attempted'), [
    ('duplicate_before', 'frame_changed', 0, False),
    ('route_before', 'route_changed', 0, False),
    ('fetch_boundary', 'frame_changed', 0, False),
    ('duplicate_after', 'frame_changed', 1, True),
    ('route_after', 'route_changed', 1, True),
    ('token_missing', 'api_token', 0, False),
    ('token_expired', 'api_token', 0, False),
    ('stop_before', 'stopped', 0, True),
    ('stop_after', 'stopped', 1, True),
    ('rpc_lost_after', 'synthetic lost RPC', 1, True),
])
def test_combined_write_refusal_preserves_uncertainty_and_never_falls_back(
        context, monkeypatch, scenario, reason, writes, attempted):
    stopped = False

    def cancel():
        if stopped:
            raise KkpRefused('stopped')

    portal, api = _write_pilot_portal(context, monkeypatch, cancel)
    portal.frame.evaluate("""scenario => {
        window.writes = 0;
        window.fetch = async () => {
            window.writes++;
            if (scenario === 'duplicate_after') frameElement.after(frameElement.cloneNode(true));
            if (scenario === 'route_after') parent.history.pushState(null, '', '/changed');
            return Response.json({IsSuccessful:true});
        };
        if (scenario === 'token_missing') sessionStorage.clear();
        if (scenario === 'token_expired') sessionStorage.setItem('cats-angular-clientuser:synthetic',
            JSON.stringify({token_type:'Bearer', access_token:'synthetic-token', expires_at:1}));
        if (scenario === 'fetch_boundary') {
            const original = window.btoa.bind(window);
            window.btoa = value => {
                frameElement.after(frameElement.cloneNode(true));
                return original(value);
            };
        }
    }""", scenario)
    if scenario == 'duplicate_before':
        portal.page.evaluate("() => { const host = document.querySelector('iframe'); host.after(host.cloneNode(true)); }")
    if scenario == 'route_before':
        portal.page.evaluate("() => history.pushState(null, '', '/changed')")
    if scenario == 'stop_before':
        stopped = True
    if scenario in ('stop_after', 'rpc_lost_after'):
        original = portal.frame_element.evaluate

        def evaluate(*args, **kwargs):
            nonlocal stopped
            result = original(*args, **kwargs)
            if scenario == 'rpc_lost_after':
                raise RuntimeError('synthetic lost RPC')
            stopped = True
            return result

        monkeypatch.setattr(portal.frame_element, 'evaluate', evaluate)
    # A refusal or lost RPC must not enter the legacy guard/evaluate path.
    monkeypatch.setattr(portal, 'guard', lambda: pytest.fail('Unexpected legacy fallback'))
    with pytest.raises(RuntimeError if scenario == 'rpc_lost_after' else KkpRefused, match=reason):
        api.create({'CaseAggregateIdentifier': api.case_id})
    assert portal.frame.evaluate('window.writes') == writes
    assert api.dispatch_attempted is attempted


def test_combined_write_pre_dispatch_refusal_keeps_previous_attempt_marker(context, monkeypatch):
    portal, api = _write_pilot_portal(context, monkeypatch)
    api.dispatch_attempted = True
    portal.page.evaluate("() => history.pushState(null, '', '/changed')")
    with pytest.raises(KkpRefused, match='route_changed'):
        api.create({'CaseAggregateIdentifier': api.case_id})
    assert api.dispatch_attempted


@pytest.mark.parametrize(('operation', 'scenario', 'expected_reason', 'expected_writes'), [
    ('create', 'ok', None, ['context', 'create']),
    ('create', 'context_timeout', 'api_unavailable', ['context']),
    ('create', 'context_rejected', 'api_rejected', ['context']),
    ('create', 'context_not_observed', 'api_shape', ['context']),
    ('create', 'timeout_applied', 'result', ['context', 'create']),
    ('create', 'timeout_not_applied', 'result', ['context', 'create']),
    ('create', 'rejected', 'create_rejected', ['context', 'create']),
    ('create', 'declined', 'consent', []),
    ('delete', 'ok', None, ['delete']),
    ('delete', 'timeout_applied', 'delete_unacknowledged', ['delete']),
    ('delete', 'timeout_not_applied', 'result', ['delete']),
    ('delete', 'wrong_removal', 'result', ['delete']),
    ('delete', 'rejected', 'delete_rejected', ['delete']),
    ('delete', 'declined', None, []),
    ('delete', 'multi_timeout_applied', 'delete_unacknowledged', ['delete']),
    ('delete', 'multi_wrong_removal', 'result', ['delete']),
    ('delete', 'multi_ok', None, ['delete', 'delete']),
    ('create', 'multi_timeout_applied', 'result', ['context', 'create']),
    ('create', 'multi_ok', None, ['context', 'create', 'create']),
])
def test_combined_write_batch_reconciles_synthetic_inventory(
        context, monkeypatch, operation, scenario, expected_reason, expected_writes):
    from support_kkp_api import PERIODS, case_payload, reference, server_row
    from spt_desktop import kkp_api
    from spt_desktop.kkp_plan import parse_input, preview_digest

    portal, api = _write_pilot_portal(context, monkeypatch)
    monkeypatch.setattr(kkp_api, '_CALL_MS', 50)
    monkeypatch.setattr(kkp_api, '_RESULT_SECONDS', 0)
    rows = [server_row('01012025'), server_row('02022025')] if operation == 'delete' else []
    case = {**case_payload(client={} if operation == 'create' else None), 'Closed': False}
    initialized = case_payload()['Context']
    portal.frame.evaluate("""args => {
        window.writes = [];
        window.calls = [];
        window.rows = args.rows;
        let currentCase = args.case;
        const waitForTimeout = signal => new Promise((_, reject) =>
            signal.addEventListener('abort', () => reject(signal.reason), {once:true}));
        window.fetch = async (path, {method, body, signal}) => {
            const route = Object.keys(args.paths).find(key => args.paths[key] === path);
            window.calls.push(route);
            if (!route) throw new Error('unexpected route');
            let payload;
            const scenario = args.scenario.replace(/^multi_/, '');
            if (route === 'case') payload = currentCase;
            else if (route === 'list') payload = window.rows;
            else if (route === 'reference') payload = args.reference;
            else if (route === 'period') payload = args.periods;
            else {
                window.writes.push({route, method, body:JSON.parse(body)});
                if (route === 'context') {
                    if (scenario === 'context_rejected') return Response.json({IsSuccessful:false});
                    if (scenario !== 'context_not_observed')
                        currentCase = {...currentCase, Context:args.initialized};
                    if (scenario === 'context_timeout') return waitForTimeout(signal);
                } else {
                    if (scenario === 'rejected') return Response.json({IsSuccessful:false});
                    if (scenario !== 'timeout_not_applied') {
                        const data = JSON.parse(body);
                        if (route === 'create') window.rows.push(data);
                        else {
                            const index = scenario === 'wrong_removal' ? 1 :
                                window.rows.findIndex(row => row.OwnerData.RecordId === data.OwnerDataRecordId);
                            if (index < 0) throw new Error('unexpected identity');
                            window.rows.splice(index, 1);
                        }
                    }
                    if (scenario.startsWith('timeout')) return waitForTimeout(signal);
                }
                payload = null;
            }
            return Response.json({IsSuccessful:true, Payload:payload});
        };
    }""", {'rows': rows, 'case': case, 'initialized': initialized, 'reference': reference(),
           'periods': [{'ReferenceDataType': 'PERIOD', 'Details': PERIODS}], 'scenario': scenario,
           'paths': {key: path for key, (_, path) in kkp_api._ROUTES.items()}})
    progress = []
    monkeypatch.setattr(portal, 'guard', lambda: pytest.fail('Unexpected legacy fallback'))

    def consent(packet):
        assert portal.frame.evaluate('window.writes.length') == 0
        assert packet['step'] == ('confirm' if operation == 'create' else 'delete')
        reply = {'confirm': scenario != 'declined', 'digest': preview_digest(packet)}
        if operation == 'delete':
            reply['delete_indices'] = [0, 1] if scenario.startswith('multi_') else [0]
        return reply

    def execute():
        if operation == 'delete':
            return kkp_api.run_api_deletion(api, consent, lambda: None, on_verified=lambda *p: progress.append(p))
        job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-02' if scenario.startswith('multi_') else '2025-01', 'taxes': ['ppn'],
                           'choices': {'ppn': {'worksheet': 'Kertas Kerja Pajak Pertambahan Nilai',
                                               'tax_objects': ['PPN untuk Penyerahan Dalam Negeri']}}})
        return kkp_api.run_api_batch(api, job, consent, lambda: None, lambda *p: progress.append(p))

    if expected_reason:
        with pytest.raises(KkpRefused, match=f'^{expected_reason}$'):
            execute()
    else:
        execute()
    writes = portal.frame.evaluate('window.writes')
    assert [write['route'] for write in writes] == expected_writes
    assert all(write['method'] == 'POST' for write in writes)
    assert progress == ([(1, 2), (2, 2)] if scenario == 'multi_ok' else [(1, 1)] if scenario == 'ok' else [])
    if operation == 'delete' and writes:
        assert writes[0]['body'] == {'OwnerDataRecordId': rows[0]['OwnerData']['RecordId']}
    if expected_writes and expected_writes[0] == 'context':
        assert writes[0]['body'] == {'AggregateIdentifier': api.case_id, 'Context': {
            'Items': [{'Key': kkp_api.WORKING_PAPER_CONTEXT, 'Value': '{"DocumentsGenerated":false}'}]}}


@pytest.mark.parametrize(('read_setting', 'write_setting'), [
    (None, None), ('1', '1'), ('0', None), (None, '0'),
    ('0', '0'), ('true', 'true'), ('', ' 0'),
])
def test_kkp_rpc_defaults_and_independent_exact_rollbacks(
        context, monkeypatch, read_setting, write_setting):
    from spt_desktop import kkp_api
    from spt_desktop.runtime import worker_environment

    portal, _api = _write_pilot_portal(context, monkeypatch)
    for name, value in [('SPT_KKP_COMBINED_READ_RPC', read_setting),
                        ('SPT_KKP_COMBINED_WRITE_RPC', write_setting)]:
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    env = worker_environment()
    # Exercise the effective worker settings, including filtering invalid values.
    for name in ('SPT_KKP_COMBINED_READ_RPC', 'SPT_KKP_COMBINED_WRITE_RPC'):
        if name in env:
            monkeypatch.setenv(name, env[name])
        else:
            monkeypatch.delenv(name, raising=False)
    api = kkp_api.KkpApi(portal, lambda: None, _api.case_id)
    assert api._combined_reads is (read_setting != '0')
    assert api._combined_writes is (write_setting != '0')
    events = []
    monkeypatch.setattr(kkp_api.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    for route, (method, path) in kkp_api._ROUTES.items():
        context.route('https://coretax.intranet.pajak.go.id' + path,
                      lambda request: request.fulfill(content_type='application/json',
                                                      body='{"IsSuccessful":true,"Payload":[]}'))
        assert api._call(route, {'Synthetic': 'fixture'} if method == 'POST' else None)[0] == 'ok'
    expected = {route: ('legacy' if read_setting == '0' else 'combined_read')
                for route in kkp_api._COMBINED_READ_ROUTES}
    expected.update({route: ('legacy' if write_setting == '0' else 'combined_write')
                     for route in kkp_api._COMBINED_WRITE_ROUTES})
    actual = [(fields['kkp_api_route'], fields['kkp_rpc_mode'])
              for event, fields in events if event == 'kkp.api_call']
    assert len(actual) == len(expected) == 7
    assert dict(actual) == expected
