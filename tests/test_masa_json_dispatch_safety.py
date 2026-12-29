"""Masa's real JSON-first dispatch must reject contradictions before DOM fallback."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import coretax_browser as browser
from coretax_json import JsonSafetyError, ORIGIN
from masa_json_fixtures import FOREIGN, SCOPE, packet, payload, selected


class Capture:
    def __init__(self, packets=(), observations=(), late=(), manifest=None):
        self.packets = list(packets)
        self.observations = list(observations)
        self.late = list(late)
        self.drained = False
        self.manifest = manifest or {'complete': True, 'reasons': []}

    def request_observations(self):
        return deepcopy(self.observations + (self.late if self.drained else []))

    def drain(self, **kwargs):
        self.drained = True
        return dict(self.manifest)

    def iter_bodies(self, **kwargs):
        return iter(self.packets)


class _Page:
    """Minimal live-page double for DOM re-verification in hybrid tests."""
    def __init__(self, url, *, closed=False):
        self.url = url
        self._closed = closed

    def is_closed(self):
        return self._closed


def _valid_detail_url(tax):
    from masa_json_fixtures import RECORD, TAXPAYER
    return ORIGIN + '/returnsheets/id-ID/synthetic-masa/' + TAXPAYER + '/' + RECORD


def _foreign_detail_url(tax):
    from masa_json_fixtures import FOREIGN, TAXPAYER
    return ORIGIN + '/returnsheets/id-ID/synthetic-masa/' + TAXPAYER + '/' + FOREIGN


def _detail_source_events(monkeypatch):
    events = []
    original = browser.diagnostics.record
    def record(event, **fields):
        if event == 'detail.source':
            events.append(dict(fields))
        return original(event, **fields)
    monkeypatch.setattr(browser.diagnostics, 'record', record)
    return events


def collect(monkeypatch, tax, capture, calls, record=None):
    def dom(*args, **kwargs):
        calls.append('dom')
        return {'sections': [{'name': 'DOM SENTINEL'}], 'capture_complete': True,
                'attachments': [], 'errors': []}
    monkeypatch.setattr(browser, 'capture_detail', dom)
    return browser._hybrid_detail(_Page(_valid_detail_url(tax)),
                                  selected(tax) if record is None else record,
                                  SCOPE, None, capture, 10, None)


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
@pytest.mark.parametrize('conflict', ['outer_tin', 'inner_record', 'inner_period',
                                     'request_record', 'custody', 'privacy', 'snapshot', 'family'])
def test_masa_dispatch_cannot_hide_response_contradictions_behind_missing_observer(monkeypatch, tax, conflict):
    data = payload(tax)
    request = None
    if conflict == 'outer_tin':
        data['TIN'] = '0000000000000099'
    elif conflict in ('inner_record', 'inner_period'):
        form = json.loads(data['FormData'])
        form['ReturnSheetRecordIdentifier' if conflict == 'inner_record' else 'TaxPeriodCode'] = FOREIGN if conflict == 'inner_record' else '02022025'
        data['FormData'] = json.dumps(form)
    elif conflict == 'request_record':
        request = {'RecordId': FOREIGN}
    elif conflict == 'privacy':
        data['Authorization'] = 'SYNTHETIC-NOT-A-CREDENTIAL'
    packets = [packet(tax, data, request=request)]
    if conflict == 'custody':
        packets[0]['context']['sha256'] = '0' * 64
    elif conflict == 'snapshot':
        changed = payload(tax)
        changed['SyntheticMarker'] = 'CHANGED'
        packets.append(packet(tax, changed, sequence=2))
    elif conflict == 'family':
        packets = [packet('PPh Unifikasi' if tax == 'PPN' else 'PPN')]
    calls = []
    with pytest.raises(JsonSafetyError):
        collect(monkeypatch, tax, Capture(packets), calls)
    assert calls == []


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
@pytest.mark.parametrize('late', [False, True])
def test_masa_request_only_conflict_is_checked_before_and_after_drain(monkeypatch, tax, late):
    endpoint = '/loadndvat/la2-grid' if tax == 'PPN' else '/loadwtr/list-i-bpu-grid'
    event = {'url': ORIGIN + '/returnsheet/api' + endpoint, 'method': 'POST', 'status': 200,
             'request_json': {'ReturnSheetRecordId': FOREIGN}}
    capture = Capture(late=[event]) if late else Capture(observations=[event])
    calls = []
    with pytest.raises(JsonSafetyError):
        collect(monkeypatch, tax, capture, calls)
    assert calls == []
    assert capture.drained is late


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
def test_masa_missing_period_binding_does_not_hide_source_period_conflict(monkeypatch, tax):
    record = selected(tax)
    record['source_fields'].pop('TaxPeriodCode')
    data = payload(tax)
    data['PeriodCode'] = '02022025'
    calls = []
    with pytest.raises(JsonSafetyError):
        collect(monkeypatch, tax, Capture([packet(tax, data)]), calls, record)
    assert calls == []


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
def test_safe_masa_without_projection_still_uses_dom_and_reports_native_ineligibility(monkeypatch, tax):
    calls = []
    result = collect(monkeypatch, tax, Capture([packet(tax)]), calls)
    assert calls == ['dom']
    assert result['sections'] == [{'name': 'DOM SENTINEL'}]
    audit = result['detail_source']
    assert audit['used'] == 'dom'
    assert 'unverified_masa_form_projection' in audit['reason']
    assert audit['coverage']['complete'] is False
    assert len(audit['json']['events']) == 1


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
def test_binding_lost_manifest_never_falls_back_even_at_matching_url(monkeypatch, tax):
    # Binding loss voids custody. Even an open page back at the matching
    # URL does not prove the original selected document is still bound, so
    # DOM is refused: PARTIAL with used='none', no capture_detail call.
    # Safe accepted packets still ran negative validation on the way here.
    manifest = {'complete': False, 'reasons': ['binding-lost']}
    calls = []
    def dom(*args, **kwargs):
        calls.append('dom')
        return {'sections': [{'name': 'DOM SENTINEL'}], 'capture_complete': True,
                'attachments': [], 'errors': []}
    monkeypatch.setattr(browser, 'capture_detail', dom)
    events = _detail_source_events(monkeypatch)
    result = browser._hybrid_detail(_Page(_valid_detail_url(tax)), selected(tax), SCOPE,
                                    None, Capture([packet(tax)], manifest=manifest), 10, None)
    assert calls == []
    assert result['capture_complete'] is False
    assert result['sections'] == []
    assert result['detail_source']['used'] == 'none'
    # Stub never runs the observer, so forms stay unavailable; the binding
    # loss itself is recorded in the capture manifest reasons.
    assert result['detail_source']['source_reason'] == 'forms_unavailable'
    assert 'binding-lost' in result['detail_source']['capture']['reasons']
    assert [event['source_used'] for event in events] == [result['detail_source']['used']]
    assert events[0]['source_reason'] == result['detail_source']['source_reason']


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
def test_binding_lost_manifest_never_reads_dom_of_foreign_page(monkeypatch, tax):
    # Same-page re-navigation to another return must never be captured as
    # the selected record: per-record partial, no DOM call.
    manifest = {'complete': False, 'reasons': ['binding-lost']}
    calls = []
    def dom(*args, **kwargs):
        calls.append('dom')
        return {'sections': [{'name': 'DOM SENTINEL'}], 'capture_complete': True,
                'attachments': [], 'errors': []}
    monkeypatch.setattr(browser, 'capture_detail', dom)
    events = _detail_source_events(monkeypatch)
    result = browser._hybrid_detail(_Page(_foreign_detail_url(tax)), selected(tax), SCOPE,
                                    None, Capture([packet(tax)], manifest=manifest), 10, None)
    assert calls == []
    assert result['capture_complete'] is False
    assert result['sections'] == []
    assert result['detail_source']['used'] == 'none'
    assert result['detail_source']['source_reason'] == 'forms_unavailable'
    assert 'binding-lost' in result['detail_source']['capture']['reasons']
    assert [event['source_used'] for event in events] == [result['detail_source']['used']]
    assert events[0]['source_reason'] == result['detail_source']['source_reason']


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
def test_binding_lost_closed_page_at_matching_url_never_reads_dom(monkeypatch, tax):
    # A closed Playwright page keeps its last (matching) URL; DOM must still
    # be refused and the audit must report used='none', never 'dom'.
    manifest = {'complete': False, 'reasons': ['binding-lost']}
    calls = []
    def dom(*args, **kwargs):
        calls.append('dom')
        return {'sections': [{'name': 'DOM SENTINEL'}], 'capture_complete': True,
                'attachments': [], 'errors': []}
    monkeypatch.setattr(browser, 'capture_detail', dom)
    events = _detail_source_events(monkeypatch)
    result = browser._hybrid_detail(_Page(_valid_detail_url(tax), closed=True), selected(tax), SCOPE,
                                    None, Capture([packet(tax)], manifest=manifest), 10, None)
    assert calls == []
    assert result['capture_complete'] is False
    assert result['sections'] == []
    assert result['detail_source']['used'] == 'none'
    assert [event['source_used'] for event in events] == [result['detail_source']['used']]
    assert events[0]['source_reason'] == result['detail_source']['source_reason']


def test_dom_fallback_refusal_rejects_closed_and_unreadable_pages():
    record = selected('PPN')
    url = _valid_detail_url('PPN')
    closed = browser._dom_fallback_refusal(_Page(url, closed=True), record, {'reasons': []})
    assert isinstance(closed, RuntimeError) and 'closed' in str(closed)
    class Unreadable:
        def __init__(self):
            self.url = url
        def is_closed(self):
            raise RuntimeError('synthetic close failure')
    unreadable = browser._dom_fallback_refusal(Unreadable(), record, {'reasons': []})
    assert isinstance(unreadable, RuntimeError) and 'closed' in str(unreadable)


@pytest.mark.parametrize('status', [401, 403])
def test_post_drain_authorization_rejection_is_fatal(monkeypatch, status):
    record = selected('PPN')
    late = {'url': ORIGIN + '/returnsheet/api/loadndvat/la2-grid', 'method': 'POST',
            'status': status, 'request_json': {'ReturnSheetRecordId': record['record_id']}}
    capture = Capture(late=[late])
    calls = []
    with pytest.raises(JsonSafetyError):
        collect(monkeypatch, 'PPN', capture, calls)
    assert capture.drained and calls == []


def test_stop_at_hybrid_fallback_boundary_emits_no_reset_and_no_dom(monkeypatch):
    # Single cancellation-aware dispatch: Stop at the fallback boundary
    # raises before any reset reporter or DOM read.
    class Stop(Exception):
        pass
    def stop():
        raise Stop
    calls = []
    def dom(*args, **kwargs):
        calls.append('dom')
        return {'sections': [{'name': 'DOM SENTINEL'}], 'capture_complete': True,
                'attachments': [], 'errors': []}
    monkeypatch.setattr(browser, 'capture_detail', dom)
    resets = []
    capture = Capture([packet('PPN')])
    capture.masa_api_first = True
    capture.report_masa_attachment_fallback = lambda: resets.append('masa')
    with pytest.raises(Stop):
        browser._hybrid_detail(_Page(_valid_detail_url('PPN')), selected('PPN'), SCOPE,
                               None, capture, 10, stop)
    assert resets == [] and calls == []


def _install_two_record_fixtures(case, monkeypatch, tmp_path, corpus, second, second_url):
    from copy import deepcopy
    import support.support_financial_evidence as financial
    import support_browser_protocol as protocol
    second_form = corpus.current_form()
    second_form['ReturnSheetRecordIdentifier'] = second['record_id']
    second_request = {'RecordId': second['record_id'], 'OnManualClick': False}
    second_exchange = {'raw': corpus.primary(form=second_form)['body'],
                       'url': corpus.PRIMARY_URL, 'status': 200,
                       'post': deepcopy(second_request)}
    second_forms = corpus.observed()
    second_forms[0]['primary']['request_json'] = deepcopy(second_request)
    second_forms[0]['projection'] = corpus.induk_projection(route=second_url)
    frames = [corpus.FRAME_URL, second_url]
    exchanges = [case.page.exchanges, [second_exchange]]
    forms_by_id = {case.record['record_id']: case.forms,
                   second['record_id']: second_forms}
    # Fake inventory serves both rows so record 2 passes row validation and
    # reaches its own verified View. Table.nth selects the active row and
    # switches the popup URL/exchanges to that record before View clicks.
    case.page.rows = [deepcopy(case.record['source_fields']),
                      deepcopy(second['source_fields'])]
    original_table_evaluate = protocol.Table.evaluate
    def evaluate_rows(self, script):
        grid = original_table_evaluate(self, script)
        grid['rows'] = [list(protocol.META.values()) for _ in self.page.rows]
        return grid
    monkeypatch.setattr(protocol.Table, 'evaluate', evaluate_rows)
    def nth_selected(self, index):
        popup = self.page.popup
        popup.url = frames[index]
        popup.closed = False
        self.page.exchanges = exchanges[index]
        return self
    monkeypatch.setattr(protocol.Table, 'nth', nth_selected)
    def observe_any(page, record, scope, capture, **kwargs):
        assert page is case.page.popup and scope == corpus.SCOPE
        case.observation_calls.append(record['record_id'])
        return deepcopy(forms_by_id[record['record_id']])
    monkeypatch.setattr(browser, 'observe_corporate_forms', observe_any, raising=False)
    def pdf_any(page, *, record, folder, check_cancel=None, **kwargs):
        assert page is case.page.popup and folder == tmp_path
        item = financial.metadata(record['record_id'])
        path = folder / item['relative_path']
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(financial.PDF)
        case.pdf_calls.append(kwargs)
        return {'attachments': [item], 'capture_complete': True, 'errors': []}
    monkeypatch.setattr(browser, 'capture_financial_detail', pdf_any, raising=False)
    def dom_any(page, **kwargs):
        case.dom_calls.append(kwargs)
        return {'sections': [{'name': 'DOM SENTINEL'}], 'capture_complete': True,
                'attachments': [], 'errors': []}
    monkeypatch.setattr(browser, 'capture_detail', dom_any)


def _install_binding_loss_hooks(monkeypatch, page_state, corpus):
    foreign_url = corpus.ORIGIN + '/returnsheets/id-ID/foreign/' + corpus.FOREIGN_ID
    state = {'lost': False}
    from coretax_json_capture import DetailJsonCapture
    original_process = DetailJsonCapture._process
    def process_then_lose(self, entry, deadline, check_cancel, **kwargs):
        # Real _process persists the accepted body file + descriptor first;
        # binding loss strikes immediately after acceptance, mid-drain, so
        # the persisted manifest itself records binding-lost incomplete.
        raw = original_process(self, entry, deadline, check_cancel, **kwargs)
        if not state['lost']:
            state['lost'] = True
            if page_state == 'closed':
                self._bound.closed = True
            else:
                self._bound.url = foreign_url
        return raw
    monkeypatch.setattr(DetailJsonCapture, '_process', process_then_lose)
    if page_state == 'matching-url':
        original_drain = DetailJsonCapture.drain
        def drain_then_return_to_matching(self, check_cancel=None):
            manifest = original_drain(self, check_cancel=check_cancel)
            if state['lost']:
                self._bound.url = self._bound_url
            return manifest
        monkeypatch.setattr(DetailJsonCapture, 'drain', drain_then_return_to_matching)


def _collect_binding_loss_case(tmp_path, monkeypatch, mode, page_state):
    from copy import deepcopy
    from support_json_hybrid import Scenario
    import support_json_corpus as corpus
    case = Scenario(tmp_path, monkeypatch, mode=mode)
    second = deepcopy(case.record)
    second.update(key='synthetic-second', record_id='00000000-0000-4000-8000-000000000004',
                  list_page=1)
    second['source_fields'] = {**second['source_fields'],
                               'RecordId': second['record_id']}
    second['source_identity'] = {**second['source_identity'],
                                 'record_id': second['record_id']}
    case.run['records'].append(second)
    second_url = (corpus.ORIGIN + '/returnsheets/id-ID/fixture-return/' +
                  corpus.TAXPAYER_ID + '/' + second['record_id'])
    _install_two_record_fixtures(case, monkeypatch, tmp_path, corpus, second, second_url)
    _install_binding_loss_hooks(monkeypatch, page_state, corpus)
    events = _detail_source_events(monkeypatch)
    result = case.collect()
    return case, second, corpus, result, list(events), second_url


@pytest.mark.parametrize('mode', ['json-first', 'json-only'])
@pytest.mark.parametrize('page_state', ['foreign', 'closed', 'matching-url'])
def test_binding_loss_collector_checkpoint_round_trips_as_partial(tmp_path, monkeypatch, mode, page_state):
    # True end-to-end sequence through the real collector and capture, in
    # both modes and across foreign, closed and matching-URL binding loss:
    # record 1's primary body is fully drained and persisted before binding
    # loss (observe hook runs, then drain holds the body, then binding is
    # lost mid-drain). Hybrid refuses DOM; collect_details persists empty
    # PARTIAL with used='none' + held URL; end-of-collection reread accepts
    # the replay; record 2 has its own distinct View URL, primary
    # request/body and observer/PDF fixture and actually completes.
    # Diagnostic source_used must match each persisted checkpoint, and no
    # COMPLETE/sections/attachments may hide under 'none' on replay.
    case, second, corpus, result, collected_events, second_url = (
        _collect_binding_loss_case(tmp_path, monkeypatch, mode, page_state))
    record = result['records'][0]
    assert case.dom_calls == []
    assert record['capture_complete'] is False
    assert record['sections'] == [] and record['attachments'] == []
    assert record['detail_source']['used'] == 'none'
    assert record['detail_url'] == corpus.FRAME_URL
    assert 'binding-lost' in record['detail_source']['capture']['reasons']
    # First body was persisted by the real drain before loss.
    assert record['detail_source']['capture']['responses']
    # Second record completed natively through its own verified View.
    assert len(result['records']) == 2
    assert case.page.view_calls == 2
    assert case.observation_calls == [case.record['record_id'], second['record_id']]
    second_record = result['records'][1]
    assert second_record['capture_complete'] is True
    assert second_record['detail_source']['used'] == 'json'
    assert second_record['detail_url'] == second_url
    assert second_record['sections'] and second_record['attachments']
    second_checkpoint = tmp_path / 'returns' / '0002.json'
    restored_second = browser.read_detail_checkpoint(second_checkpoint, second_record,
                                                      corpus.SCOPE, detail_source=mode)
    assert restored_second['capture_complete'] is True
    assert restored_second['detail_url'] == second_url
    assert restored_second['sections']
    # End-of-collection reread already ran inside collect(); replay again.
    checkpoint = tmp_path / 'returns' / '0001.json'
    restored = browser.read_detail_checkpoint(checkpoint, record, corpus.SCOPE,
                                              detail_source=mode)
    assert restored['capture_complete'] is False
    assert restored['sections'] == [] and restored['attachments'] == []
    assert restored['detail_url'] == corpus.FRAME_URL
    assert restored['detail_source']['used'] == 'none'
    # One diagnostic per record, matching the persisted checkpoint used value.
    assert len(collected_events) == 2
    assert [event['source_used'] for event in collected_events] == ['none', 'json']
    assert collected_events[0]['source_used'] == restored['detail_source']['used'] == 'none'
    assert collected_events[1]['source_used'] == restored_second['detail_source']['used'] == 'json'
    # No completed payload may hide under 'none' on replay.
    bad = json.loads(checkpoint.read_text(encoding='utf-8'))
    bad['sections'] = [{'name': 'INJECTED'}]
    checkpoint.write_text(json.dumps(bad), encoding='utf-8')
    with pytest.raises(JsonSafetyError):
        browser.read_detail_checkpoint(checkpoint, record, corpus.SCOPE,
                                       detail_source=mode)


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
def test_binding_lost_manifest_with_contradictory_packet_stays_fatal(monkeypatch, tax):
    # Accepted packet with foreign TIN must remain fatal even when custody
    # is incomplete for an unrelated binding loss.
    manifest = {'complete': False, 'reasons': ['binding-lost']}
    data = payload(tax)
    data['TIN'] = '0000000000000099'
    calls = []
    with pytest.raises(JsonSafetyError):
        browser._hybrid_detail(_Page(_valid_detail_url(tax)), selected(tax), SCOPE,
                               None, Capture([packet(tax, data)], manifest=manifest), 10, None)
    assert calls == []


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
@pytest.mark.parametrize('status', [200, 500])
def test_failed_non_authorization_response_with_consistent_identity_can_fall_back(monkeypatch, tax, status):
    calls = []
    result = collect(monkeypatch, tax, Capture([packet(tax, status=status, successful=False)]), calls)
    assert calls == ['dom']
    assert result['detail_source']['used'] == 'dom'
    assert 'failed_masa_primary_response' in result['detail_source']['reason']


def test_staged_worker_rejects_foreign_masa_request_without_repo_imports(tmp_path):
    from spt_desktop.runtime import WORKER_FILES
    source = Path(__file__).resolve().parents[1]
    worker = tmp_path / 'worker'
    for relative in WORKER_FILES:
        target = worker / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    script = '''import json,sys
sys.path.insert(0,sys.argv[1])
import coretax_browser as b
from coretax_json import JsonSafetyError
x=json.load(sys.stdin)
class Capture:
    def request_observations(self): return [x['event']]
    def drain(self,**kwargs): return {'complete':True,'reasons':[]}
    def iter_bodies(self,**kwargs): return iter(())
b.capture_detail=lambda *a,**kw: sys.exit(17)
try:
    b._hybrid_detail(None,x['record'],x['scope'],None,Capture(),1,None)
except JsonSafetyError:
    print('foreign Masa request blocked')
else:
    sys.exit(18)
'''
    fixture = {'record': selected('PPN'), 'scope': SCOPE,
               'event': {'url': ORIGIN + '/returnsheet/api/loadndvat/la2-grid', 'method': 'POST',
                         'request_json': {'ReturnSheetRecordId': FOREIGN}, 'status': 200}}
    result = subprocess.run([sys.executable, '-I', '-c', script, str(worker)], cwd=tmp_path,
                            input=json.dumps(fixture), text=True, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == 'foreign Masa request blocked'
