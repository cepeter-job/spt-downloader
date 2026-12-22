"""Synthetic coverage of the Audit Program case/form iframe binding."""

import pytest

from support_isolated_browser import browser as browser, context as context
from spt_desktop import audit_program_browser
from spt_desktop.audit_program_api import (
    AuditProgramRefused, AuditProgramWriteNotSent,
)
from spt_desktop.audit_program_browser import (
    AuditProgramPage, case_id_from_url, component_id_from_frame, sub_process_id_from_frame,
)
from coretax_portal_request import CORETAX_BROWSER_REQUEST, CORETAX_ORIGIN, CORETAX_SESSION_PREFIX


CASE_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
SUB_PROCESS_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
COMPONENT_ID = 'cccccccc-cccc-cccc-cccc-cccccccccccc'
_CASE = f'{CORETAX_ORIGIN}/case-management/id-ID/case-routing/{CASE_ID}'
_FRAME = (f'{CORETAX_ORIGIN}/case-components/id-ID/form-render/{CASE_ID}'
          f'?subProcessId={SUB_PROCESS_ID}&componentId={COMPONENT_ID}&_pageVersion=1')
_HOST = ('<iframe class="connector-iframe" src="{frame}" '
         'componentrecordid="{component}"></iframe>')
_COMPONENT = '''
<button id="save" type="submit">Simpan</button>
<script>
window.clicks = 0;
window.reads = 0;
window.writes = 0;
document.getElementById('save').addEventListener('click', () => { window.clicks++; });
</script>
'''


def _serve(context, frame=_FRAME, component=_COMPONENT):
    host = _HOST.format(frame=frame.replace('&', '&amp;'), component=COMPONENT_ID)
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        host if route.request.url == _CASE else component
    )) if route.request.url in (_CASE, frame) else route.abort())


def _request(path):
    return {
        'origin': CORETAX_ORIGIN, 'tokenPrefix': CORETAX_SESSION_PREFIX,
        'method': 'POST', 'path': path, 'body': {'Synthetic': True},
        'timeoutMs': 5000, 'maxChars': 100000,
    }


def _token(portal):
    portal.frame.evaluate("""() => sessionStorage.setItem(
        'cats-angular-clientuser:synthetic',
        JSON.stringify({token_type:'Bearer', access_token:'synthetic-token', expires_at:4102444800})
    )""")


def test_frame_url_helpers_require_exact_shape():
    assert case_id_from_url(_CASE) == CASE_ID
    assert sub_process_id_from_frame(_FRAME) == SUB_PROCESS_ID
    assert component_id_from_frame(_FRAME) == COMPONENT_ID
    with pytest.raises(AuditProgramRefused, match='case'):
        case_id_from_url(f'{CORETAX_ORIGIN}/case-management/id-ID/case-routing/not-a-guid')
    with pytest.raises(AuditProgramRefused, match='case'):
        case_id_from_url(f'https://example.com/case-management/id-ID/case-routing/{CASE_ID}')
    with pytest.raises(AuditProgramRefused, match='frame'):
        sub_process_id_from_frame('https://example.com/form-render/x')
    with pytest.raises(AuditProgramRefused, match='frame'):
        component_id_from_frame(f'{CORETAX_ORIGIN}/case-components/id-ID/form-render/{CASE_ID}')
    with pytest.raises(AuditProgramRefused, match='frame'):
        component_id_from_frame(f'{CORETAX_ORIGIN}/other?componentId={COMPONENT_ID}')


def test_binding_records_load_steps_and_never_clicks(context, monkeypatch):
    events = []
    monkeypatch.setattr(audit_program_browser.diagnostics, 'record',
                        lambda event, **fields: events.append((event, fields)))
    _serve(context)
    portal = AuditProgramPage(context.new_page(), _CASE, lambda: None)
    assert portal.case_id == CASE_ID
    assert portal.frame_url == _FRAME
    assert portal.guard() == {}
    steps = [fields['audit_program_load_step'] for event, fields in events
             if event == 'audit_program.load_timing']
    assert steps == ['navigation', 'frame', 'view', 'routing']
    assert all(fields['duration_ms'] >= 0 for event, fields in events
               if event == 'audit_program.load_timing')
    assert portal.frame.evaluate('window.clicks') == 0


def test_routing_binding_matches_frame_ids(context):
    _serve(context)
    portal = AuditProgramPage(context.new_page(), _CASE, lambda: None)
    assert portal.frame_ids() == (SUB_PROCESS_ID, COMPONENT_ID)
    portal.require_routing(SUB_PROCESS_ID, COMPONENT_ID)
    assert portal.guard() == {}
    with pytest.raises(AuditProgramRefused, match='frame_binding'):
        portal.require_routing(SUB_PROCESS_ID, '00000000-0000-4000-8000-000000000099')


def test_frame_requires_same_case_id(context):
    wrong_case = 'dddddddd-dddd-dddd-dddd-dddddddddddd'
    _serve(context, frame=_FRAME.replace(CASE_ID, wrong_case))
    with pytest.raises(AuditProgramRefused, match='case_binding'):
        AuditProgramPage(context.new_page(), _CASE, lambda: None)


def test_multiple_matching_frames_are_refused(context):
    host = _HOST.format(frame=_FRAME.replace('&', '&amp;'), component=COMPONENT_ID)
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        host + host if route.request.url == _CASE else _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    with pytest.raises(AuditProgramRefused, match='frame'):
        AuditProgramPage(context.new_page(), _CASE, lambda: None)


def test_duplicate_save_buttons_are_refused(context):
    _serve(context, component='<button type="submit">Simpan</button>'
                             '<button type="submit">Simpan</button>')
    with pytest.raises(AuditProgramRefused, match='frame'):
        AuditProgramPage(context.new_page(), _CASE, lambda: None)


def test_disabled_save_button_times_out(context, monkeypatch):
    monkeypatch.setattr(audit_program_browser, '_FRAME_READY_SECONDS', 0.2)
    _serve(context, component='<button type="submit" disabled>Simpan</button>')
    with pytest.raises(AuditProgramRefused, match='frame'):
        AuditProgramPage(context.new_page(), _CASE, lambda: None)


def test_read_pre_dispatch_refusal_is_not_write_not_sent(context):
    _serve(context)
    portal = AuditProgramPage(context.new_page(), _CASE, lambda: None)
    portal.page.evaluate("""() => {
        const host = document.querySelector('iframe.connector-iframe');
        host.after(host.cloneNode(true));
    }""")
    with pytest.raises(AuditProgramRefused, match='frame_changed'):
        portal.evaluate_read(CORETAX_BROWSER_REQUEST, _request('/synthetic-read'))


def test_guard_refuses_a_replaced_iframe_or_changed_case_route(context):
    _serve(context)
    page = context.new_page()
    portal = AuditProgramPage(page, _CASE, lambda: None)
    page.evaluate("""() => {
        const host = document.querySelector('iframe.connector-iframe');
        host.after(host.cloneNode(true));
    }""")
    with pytest.raises(AuditProgramRefused, match='frame_changed'):
        portal.guard()
    page.evaluate("() => history.pushState(null, '', '/case-management/id-ID/other')")
    with pytest.raises(AuditProgramRefused, match='route_changed'):
        portal.guard()


def test_stop_before_navigation_never_loads_the_case(context):
    _serve(context)
    page = context.new_page()

    def stop():
        raise AuditProgramRefused('stopped')

    with pytest.raises(AuditProgramRefused, match='stopped'):
        AuditProgramPage(page, _CASE, stop)
    assert page.url == 'about:blank'


def test_read_and_write_run_in_the_bound_frame(context):
    _serve(context)
    reads = []
    writes = []

    def respond(request):
        writes.append(request.request.url)
        request.fulfill(content_type='application/json',
                        body='{"IsSuccessful":true,"ErrorCode":0,"Payload":[]}')

    context.route('**/synthetic-read', lambda request: (
        reads.append(request.request.url),
        request.fulfill(content_type='application/json',
                        body='{"IsSuccessful":true,"ErrorCode":0,"Payload":[]}'),
    ))
    context.route('**/synthetic-write', respond)
    portal = AuditProgramPage(context.new_page(), _CASE, lambda: None)
    _token(portal)
    assert portal.evaluate_read(CORETAX_BROWSER_REQUEST, _request('/synthetic-read')) == {
        'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': []},
    }
    assert portal.evaluate_write(CORETAX_BROWSER_REQUEST, _request('/synthetic-write')) == {
        'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': []},
    }
    assert reads == [CORETAX_ORIGIN + '/synthetic-read']
    assert writes == [CORETAX_ORIGIN + '/synthetic-write']


def test_write_pre_dispatch_refusal_does_not_fetch(context):
    _serve(context)
    writes = []
    context.route('**/synthetic-write', lambda request: (
        writes.append(request.request.url),
        request.fulfill(content_type='application/json', body='{"IsSuccessful":true}'),
    ))
    portal = AuditProgramPage(context.new_page(), _CASE, lambda: None)
    _token(portal)
    portal.page.evaluate("""() => {
        const host = document.querySelector('iframe.connector-iframe');
        host.after(host.cloneNode(true));
    }""")
    with pytest.raises(AuditProgramWriteNotSent, match='frame_changed'):
        portal.evaluate_write(CORETAX_BROWSER_REQUEST, _request('/synthetic-write'))
    assert writes == []


def test_write_pre_dispatch_frame_binding_is_not_sent(context):
    _serve(context)
    writes = []
    context.route('**/synthetic-write', lambda request: (
        writes.append(request.request.url),
        request.fulfill(content_type='application/json', body='{"IsSuccessful":true}'),
    ))
    portal = AuditProgramPage(context.new_page(), _CASE, lambda: None)
    _token(portal)
    portal.require_routing(SUB_PROCESS_ID, COMPONENT_ID)
    portal.frame_ids = lambda: (SUB_PROCESS_ID, '00000000-0000-4000-8000-000000000099')
    with pytest.raises(AuditProgramWriteNotSent, match='frame_binding'):
        portal.evaluate_write(CORETAX_BROWSER_REQUEST, _request('/synthetic-write'))
    assert writes == []
    with pytest.raises(AuditProgramRefused, match='frame_binding'):
        portal.evaluate_read(CORETAX_BROWSER_REQUEST, _request('/synthetic-read'))


def test_write_before_receipt_then_frame_binding_guard_is_not_sent(context, monkeypatch):
    _serve(context)
    writes = []
    context.route('**/synthetic-write', lambda request: (
        writes.append(request.request.url),
        request.fulfill(content_type='application/json', body='{"IsSuccessful":true}'),
    ))
    portal = AuditProgramPage(context.new_page(), _CASE, lambda: None)
    _token(portal)
    portal.require_routing(SUB_PROCESS_ID, COMPONENT_ID)
    local_guard = portal._read_local_guard
    guard_calls = 0

    def guard():
        nonlocal guard_calls
        guard_calls += 1
        if guard_calls == 2:
            raise AuditProgramRefused('frame_binding')
        local_guard()

    monkeypatch.setattr(portal, '_read_local_guard', guard)

    class Receipt:
        def evaluate(self, script, args):
            assert args['write'] is True
            return {'reason': 'frame_changed', 'stage': 'before'}

    portal.frame_element = Receipt()
    with pytest.raises(AuditProgramWriteNotSent, match='frame_binding'):
        portal.evaluate_write(CORETAX_BROWSER_REQUEST, _request('/synthetic-write'))
    assert guard_calls == 2
    assert writes == []


def test_write_after_receipt_refusal_is_not_write_not_sent(context):
    _serve(context)
    portal = AuditProgramPage(context.new_page(), _CASE, lambda: None)
    _token(portal)
    portal.require_routing(SUB_PROCESS_ID, COMPONENT_ID)

    class Receipt:
        def evaluate(self, script, args):
            assert args['write'] is True
            return {'reason': 'frame_changed', 'stage': 'after'}

    portal.frame_element = Receipt()
    with pytest.raises(AuditProgramRefused, match='frame_changed') as error:
        portal.evaluate_write(CORETAX_BROWSER_REQUEST, _request('/synthetic-write'))
    assert type(error.value) is AuditProgramRefused
