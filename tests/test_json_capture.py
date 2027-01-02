"""Synthetic owned-detail capture contracts; execution is runner-only.

Protocol doubles isolate event ordering, budgets and failure injection. Native
Edge fixtures below verify initial prefill ownership against real Playwright.
"""
import hashlib
import importlib
import importlib.util
import inspect
import json
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import weakref

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from support_json_network import (
    API_URL, Context, Frame, ORIGIN, RAW, Request, Response, Signals, exchange
)

TAXPAYER = 'fixture-taxpayer'
RECORD = 'fixture-record'
LIST_URL = ORIGIN + '/returnsheets/id-ID/submitted-returnsheets/' + TAXPAYER
DETAIL_URL = ORIGIN + '/returnsheets/id-ID/fixture-return/' + TAXPAYER + '/' + RECORD
SCOPE = ['0000000000000001', 2024, 'period']
def capture_module():
    # Missing feature must fail in the test body, not during collection/setup.
    assert importlib.util.find_spec('coretax_json_capture') is not None, 'Owned detail JSON capture is not implemented'
    module = importlib.import_module('coretax_json_capture')
    assert callable(getattr(module, 'DetailJsonCapture', None)), 'Public DetailJsonCapture contract is missing'
    return module


def record():
    return {'key': 'fixture-key', 'record_id': RECORD, 'list_url': LIST_URL,
            'list_page': 1, 'row_position': 0, 'source_status': 'SPT Dilaporkan',
            'meta': {'Jenis Pajak': 'Fixture', 'Masa Pajak': 'Januari 2024', 'Model SPT': 'Normal'}}


class Page(Signals):
    def __init__(self, context, url=LIST_URL, *, opener=None):
        super().__init__()
        self.context = context
        self.url = url
        self.main_frame = Frame(self)
        self.frames = [self.main_frame]
        self._opener = opener
        self._closed = False
        context.pages.append(self)

    def opener(self):
        return self._opener

    def is_closed(self):
        return self._closed

    def wait_for_timeout(self, milliseconds):
        self.context.ticks += milliseconds / 1000
        callback, self.context.on_pump = self.context.on_pump, None
        if callback:
            callback()

    def evaluate_handle(self, script):
        return SimpleNamespace(
            evaluate=lambda *args, **kwargs: None,
            dispose=lambda: None,
        )


def new_capture(module, context, page, folder, **kwargs):
    return module.DetailJsonCapture(context, page, record(), list(SCOPE), folder, ordinal=7, **kwargs)


def clock(module, context, monkeypatch):
    # Inject only time, not the production ownership/serialization decisions.
    monkeypatch.setattr(module.time, 'monotonic', lambda: context.ticks)


def stored(folder, result):
    manifest = Path(result['manifest'])
    assert not manifest.is_absolute() and '..' not in manifest.parts
    assert manifest.parts[:3] == ('returns', 'json', '0007')
    assert TAXPAYER not in str(manifest) and RECORD not in str(manifest)
    assert manifest.name == 'manifest.json'
    return json.loads((folder / manifest).read_text(encoding='utf-8'))


def test_completed_body_is_read_only_during_drain_and_saved_byte_for_byte(tmp_path):
    module = capture_module()
    context, page = Context(), None
    page = Page(context)
    with new_capture(module, context, page, tmp_path) as capture:
        page.url = DETAIL_URL
        response = exchange(context, page)
        assert response.reads == 0
        capture.bind_detail_page(page)
        result = capture.drain()
        assert response.reads == 1
        assert result['complete'] is True
        assert result['counts']['accepted'] == 1
        assert result['limits'] == {'responses': 1024, 'body_bytes': 33554432,
                                    'attempt_bytes': 134217728, 'drain_seconds': 20}
        saved = stored(tmp_path, result)
        descriptor = saved['responses'][0]
        assert (tmp_path / descriptor['relative_path']).read_bytes() == RAW
        assert descriptor['bytes'] == len(RAW)
        assert descriptor['sha256'] == hashlib.sha256(RAW).hexdigest()
        assert descriptor['url'] == API_URL and descriptor['method'] == 'POST'
        assert descriptor['status'] == 200 and descriptor['frame_url'] == DETAIL_URL
        assert descriptor['identity_validated'] is False, 'Navigation attribution is not payload identity proof'
        assert saved['record_id'] == RECORD and saved['scope'] == SCOPE
    assert not any(context.listeners.values()) and not any(page.listeners.values())


def test_request_observations_returns_detached_nested_metadata(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context)
    payload = {'Rows': 10, 'Filters': [], 'Nested': {'Codes': ['a', None, True, 1.5]}}
    with new_capture(module, context, page, tmp_path) as capture:
        page.url = DETAIL_URL
        exchange(context, page, post=payload)
        capture.bind_detail_page(page)
        expected = [{
            'url': API_URL, 'method': 'POST', 'frame_url': DETAIL_URL,
            'sequence': 1, 'request_json': payload, 'status': 200,
        }]
        observed = capture.request_observations()
        assert observed == expected
        observed[0]['url'] = 'mutated'
        observed[0]['status'] = 401
        observed[0]['request_json']['Filters'].append('mutated')
        observed[0]['request_json']['Nested']['Codes'].append('mutated')
        assert capture.request_observations() == expected


def test_bound_observation_snapshots_are_six_field_read_only_and_detached(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context)
    payload = {'Rows': 10, 'Filters': [], 'Nested': {'Codes': ['a', None, True, 1.5]}}
    with new_capture(module, context, page, tmp_path) as capture:
        page.url = DETAIL_URL
        exchange(context, page, post=payload)
        capture.bind_detail_page(page)
        expected = capture.request_observations()
        snapshots = capture._bound_observations()
        assert snapshots == expected
        assert all(tuple(item) == ('url', 'method', 'frame_url', 'sequence',
                                   'request_json', 'status') for item in snapshots)
        assert 'target' not in snapshots[0]
        snapshots[0]['url'] = 'mutated'
        snapshots[0]['status'] = 401
        snapshots[0]['sequence'] = 99
        assert capture.request_observations() == expected
        with pytest.raises(TypeError):
            snapshots[0]['request_json']['Filters'].append('mutated')
        with pytest.raises(TypeError):
            snapshots[0]['request_json']['Nested']['Codes'].append('mutated')
        with pytest.raises(TypeError):
            snapshots[0]['request_json']['Nested'] = {}
        assert capture.request_observations() == expected


def test_l3b_paginator_refuses_status_change_during_overlay_pump(tmp_path, monkeypatch):
    import time
    import coretax_browser
    from coretax_json import CORPORATE_L3_GRID_URL

    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    query = {
        'ReturnSheetRecordId': RECORD, 'PeriodYear': '2025', 'First': 10,
        'Rows': 10, 'SortField': 'WithholdingSlipsDate', 'SortOrder': 1,
        'Filters': [], 'LanguageId': 'id-ID',
    }
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, url=CORPORATE_L3_GRID_URL, post=query)
        capture.bind_detail_page(page)
        initial = capture._bound_observations()[0]
        state = {'zero': False, 'request': None}

        def evaluate(script, *args):
            if 'p-paginator-first' in script:
                state['zero'] = True
                request = Request(page, url=CORPORATE_L3_GRID_URL,
                                  post={**query, 'First': 0})
                response = Response(request)
                context.emit('request', request)
                context.emit('response', response)
                request.finished = True
                context.emit('requestfinished', request)
                state['request'] = request
                return True
            return {
                'size': '10',
                'marker': ('Showing 1 of 20 entries' if state['zero']
                           else 'Showing 11 of 20 entries'),
                'first': state['zero'],
            }

        owner = SimpleNamespace(evaluate=evaluate)
        monkeypatch.setattr(
            coretax_browser, 'wait_idle',
            lambda page, timeout_ms=0, settle=True: page.wait_for_timeout(1))

        def late_status_change():
            context.emit('response', Response(state['request'], status=401))

        context.on_pump = late_status_change
        result, refusal = capture._initialize_l3b_paginator(
            owner, initial, 20, time.monotonic() + 5, None,
            lambda: capture._bound is page)
        assert result is None and refusal == 'first_response'


def test_headers_received_but_pending_body_is_not_read_or_certified_complete(tmp_path, monkeypatch):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    clock(module, context, monkeypatch)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page, finish=False)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert response.reads == 0 and not result['responses']
        assert result['complete'] is False and result['counts']['pending'] == 1
        assert 'response-pending' in result['reasons']
        assert 20 <= context.ticks <= 20.5


def test_pending_completion_during_event_pump_is_captured(tmp_path, monkeypatch):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    clock(module, context, monkeypatch)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page, finish=False)
        def finish():
            response.request.finished = True
            context.emit('requestfinished', response.request)
        context.on_pump = finish
        capture.bind_detail_page(page)
        result = capture.drain()
        assert result['complete'] is True and result['counts']['accepted'] == 1
        assert response.reads == 1


@pytest.mark.parametrize('foreign', ['tab', 'context', 'subframe', 'old-request', 'other-popup'])
def test_foreign_or_pre_epoch_requests_never_become_detail_evidence(tmp_path, foreign):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    target, frame = page, None
    if foreign == 'tab':
        target = Page(context, DETAIL_URL)
    elif foreign == 'context':
        target = Page(Context(), DETAIL_URL)
    elif foreign == 'subframe':
        frame = Frame(page, parent=page.main_frame)
    elif foreign == 'other-popup':
        target = Page(context, DETAIL_URL, opener=page)
    old = Request(page)
    old_response = Response(old)
    context.emit('request', old)
    with new_capture(module, context, page, tmp_path) as capture:
        if foreign == 'old-request':
            old.finished = True
            context.emit('response', old_response)
            context.emit('requestfinished', old)
            response = old_response
        else:
            response = exchange(context, target, frame=frame)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and response.reads == 0
        assert result['counts']['accepted'] == 0


def test_old_attempt_is_not_replayed_into_new_attempt(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as first:
        delayed = exchange(context, page, finish=False)
        first.bind_detail_page(page)
    with new_capture(module, context, page, tmp_path) as second:
        delayed.request.finished = True
        context.emit('response', delayed)
        context.emit('requestfinished', delayed.request)
        second.bind_detail_page(page)
        result = second.drain()
        assert not result['responses'] and delayed.reads == 0


@pytest.mark.parametrize('url', [
    ORIGIN + '/returnsheet/api/returnsheetssubmitted',
    ORIGIN + '/identityprovider/api/token',
    API_URL + '?access_token=fixture-sensitive-marker',
    'https://untrusted.invalid/returnsheet/api/prefillfixture',
])
def test_listing_auth_and_secret_or_foreign_urls_are_excluded_without_body_read(tmp_path, url):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page, url=url)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and response.reads == 0
    assert all(b'fixture-sensitive-marker' not in p.read_bytes() for p in tmp_path.rglob('*') if p.is_file())


@pytest.mark.parametrize('value', [
    {'Password': 'fixture-sensitive-marker'},
    {'nested': [{'authorization': 'fixture-sensitive-marker'}]},
    {'Payload': {'CurrentFormData': json.dumps({'refresh_token': 'fixture-sensitive-marker'})}},
    {'Payload': {'CurrentFormData': json.dumps(json.dumps({'ApiKey': 'fixture-sensitive-marker'}))}},
    {'Payload': {'Memo': 'Bearer fixture-sensitive-marker'}},
])
def test_secret_bearing_outer_or_embedded_json_is_rejected_whole_not_redacted(tmp_path, value):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    raw = json.dumps(value).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and 'secret-body' in result['reasons']
        assert result['complete'] is False
    files = [p for p in tmp_path.rglob('*') if p.is_file()]
    assert files and all(b'fixture-sensitive-marker' not in p.read_bytes() for p in files)
    assert not any(p.suffix == '.json' and p.name != 'manifest.json' for p in files)


@pytest.mark.parametrize('text', [
    '[Catatan]', '{bukan json', '"kutipan', '[Catatan tanpa JSON]',
])
def test_plain_text_with_json_delimiters_is_captured_without_false_privacy_refusal(tmp_path, text):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    raw = json.dumps({'Payload': {'CurrentFormData': text}}).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert result['complete'] is True
        saved = stored(tmp_path, result)
        assert saved['counts']['accepted'] == 1
        assert (tmp_path / saved['responses'][0]['relative_path']).read_bytes() == raw


@pytest.mark.parametrize('text', [
    '{not json "password": "fixture-sensitive-marker"}',
    '{"token": "fixture-sensitive-marker", broken}',
    "{not json 'password': 'fixture-sensitive-marker'}",
    '{not json "pass.word": "fixture-sensitive-marker"}',
    '{not json "access token": "fixture-sensitive-marker"}',
    '{not json \\"password\\": \\"fixture-sensitive-marker\\"}',
    '{"\\u0070assword": "fixture-sensitive-marker", broken}',
    '{pa\\u017f\\u017fword: "fixture-sensitive-marker"}',
])
def test_secret_property_in_malformed_embedded_text_is_still_rejected(tmp_path, text):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    raw = json.dumps({'Payload': {'CurrentFormData': text}}).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and 'secret-body' in result['reasons']
        assert result['complete'] is False
    files = [p for p in tmp_path.rglob('*') if p.is_file()]
    assert files and all(b'fixture-sensitive-marker' not in p.read_bytes() for p in files)


@pytest.mark.parametrize('text', [
    '{ "bukan_json": }', '{"bukan_json": 1', '[Catatan: 12]', '"Catatan: 12',
    '{field\\u003a 12', '{field\\x3a 12',
])
def test_ambiguous_structured_plain_text_is_refused(tmp_path, text):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    raw = json.dumps({'Payload': {'CurrentFormData': text}}).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and result['complete'] is False
    assert not list(tmp_path.rglob('response-*.json'))


@pytest.mark.parametrize('text', [
    '{"a": "fixture-sensitive-marker", "a": 2}',
    '{"a": "fixture-sensitive-marker", "b": NaN}',
    '{"a": "fixture-sensitive-marker", "b": Infinity}',
])
def test_embedded_json_strict_policy_failure_rejects_whole_capture(tmp_path, text):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    raw = json.dumps({'Payload': {'CurrentFormData': text}}).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and 'invalid-json' in result['reasons']
        assert result['complete'] is False
    files = [p for p in tmp_path.rglob('*') if p.is_file()]
    assert files and all(b'fixture-sensitive-marker' not in p.read_bytes() for p in files)
    assert not list(tmp_path.rglob('response-*.json'))


def test_embedded_json_decoder_failure_rejects_whole_capture(tmp_path, monkeypatch):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    text = '{"decoder": "fixture-sensitive-marker"}'
    decode = module._json

    def fail_embedded(value):
        if value == text:
            raise RecursionError('fixture-private-decoder-error')
        return decode(value)

    monkeypatch.setattr(module, '_json', fail_embedded)
    raw = json.dumps({'Payload': {'CurrentFormData': text}}).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and 'invalid-json' in result['reasons']
        assert result['complete'] is False
    files = [p for p in tmp_path.rglob('*') if p.is_file()]
    assert files and all(b'fixture-sensitive-marker' not in p.read_bytes() for p in files)
    assert not list(tmp_path.rglob('response-*.json'))


def test_normalization_budget_exhaustion_rejects_capture_without_persisting_payload(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    text = '{' + '\\' * 64 + ' fixture-sensitive-marker'
    raw = json.dumps({'Payload': {'CurrentFormData': text}}).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and 'secret-body' in result['reasons']
        assert result['complete'] is False
    files = [p for p in tmp_path.rglob('*') if p.is_file()]
    assert files and all(b'fixture-sensitive-marker' not in p.read_bytes() for p in files)
    assert not list(tmp_path.rglob('response-*.json'))


def test_deeply_nested_json_is_inspected_without_depth_refusal(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    nested = 0
    for _ in range(70):
        nested = [nested]
    raw = json.dumps({'Payload': nested}).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert result['complete'] is True
        assert stored(tmp_path, result)['counts']['accepted'] == 1


def test_sensitive_request_body_is_not_persisted_as_context(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, post={'Password': 'fixture-sensitive-marker'})
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses']
    assert all(b'fixture-sensitive-marker' not in p.read_bytes() for p in tmp_path.rglob('*') if p.is_file())


@pytest.mark.parametrize('declared', [str(32 * 1024 * 1024 + 1), '-1', 'invalid'])
def test_declared_length_rejected_before_body_read(tmp_path, declared):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page, declared=declared)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert response.reads == 0 and not result['responses']
        assert result['complete'] is False and 'body-size-limit' in result['reasons']


def test_actual_oversized_body_cannot_evade_small_declared_length(tmp_path, monkeypatch):
    module = capture_module()
    monkeypatch.setattr(module, 'MAX_BODY_BYTES', 64)
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page, raw=b'{"Data":"' + b'x' * 65 + b'"}', declared='1')
        capture.bind_detail_page(page)
        result = capture.drain()
        assert response.reads == 1 and not result['responses']
        assert result['complete'] is False and 'body-size-limit' in result['reasons']


def test_attempt_budget_does_not_persist_over_budget_body(tmp_path, monkeypatch):
    module = capture_module()
    monkeypatch.setattr(module, 'MAX_TOTAL_BYTES', 50)
    context = Context()
    page = Page(context, DETAIL_URL)
    raw = b'{"Data":"' + b'x' * 20 + b'"}'
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw)
        exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert len(result['responses']) == 1
        assert result['complete'] is False and 'attempt-byte-limit' in result['reasons']
        assert sum(d['bytes'] for d in result['responses']) <= 50


def test_more_than_1024_owned_responses_cannot_be_certified_complete(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        for _ in range(1025):
            exchange(context, page, raw=b'{}')
        capture.bind_detail_page(page)
        result = capture.drain()
        assert len(result['responses']) <= 1024
        assert result['complete'] is False and 'response-limit' in result['reasons']


def test_failed_request_is_partial_and_exception_text_never_reaches_manifest(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        request = Request(page)
        context.emit('request', request)
        request.failure = 'fixture-sensitive-marker in browser failure'
        context.emit('requestfailed', request)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert result['complete'] is False and 'request-failed' in result['reasons']
    assert all(b'fixture-sensitive-marker' not in p.read_bytes() for p in tmp_path.rglob('*') if p.is_file())


def _masa_seed_case():
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    selected = record()
    selected['meta']['Jenis Pajak'] = 'PPh Unifikasi'
    grid_url = ORIGIN + '/returnsheet/api/loadwtr/attachment-i-grid'
    post = {'ReturnSheetRecordId': RECORD, 'First': 0, 'Rows': 10, 'Filters': []}
    return module, context, page, selected, grid_url, post


def test_failed_masa_grid_seed_quarantines_once_for_tab_reacquire(tmp_path):
    module, context, page, selected, grid_url, post = _masa_seed_case()
    with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path,
                                  ordinal=7, masa_api_first='unifikasi') as capture:
        capture.bind_detail_page(page)
        first = Request(page, url=grid_url, post=post)
        context.emit('request', first)
        context.emit('requestfailed', first)
        assert 'request-failed' not in capture._reasons
        assert capture.masa_seed_reacquire_pending(grid_url)
        assert capture.masa_failed_seed_sequences(grid_url) == {capture._observations[-1]['sequence']}
        assert capture.begin_masa_seed_reacquire(grid_url)
        assert not capture.masa_seed_reacquire_pending(grid_url)
        second = Request(page, url=grid_url, post=post)
        context.emit('request', second)
        context.emit('requestfailed', second)
        assert 'request-failed' in capture._reasons
        result = capture.drain()
        assert result['complete'] is False and 'request-failed' in result['reasons']


def test_failed_masa_primary_still_poisons_capture(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    selected = record()
    selected['meta']['Jenis Pajak'] = 'PPh Unifikasi'
    primary_url = ORIGIN + '/returnsheet/api/prefillreturnsheet/withholding-tax'
    with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path,
                                  ordinal=7, masa_api_first='unifikasi') as capture:
        capture.bind_detail_page(page)
        request = Request(page, url=primary_url, post={'RecordId': RECORD})
        context.emit('request', request)
        context.emit('requestfailed', request)
        assert 'request-failed' in capture._reasons
        result = capture.drain()
        assert result['complete'] is False


def test_second_failed_masa_seed_before_reacquire_poisons(tmp_path):
    module, context, page, selected, grid_url, post = _masa_seed_case()
    with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path,
                                  ordinal=7, masa_api_first='unifikasi') as capture:
        capture.bind_detail_page(page)
        first = Request(page, url=grid_url, post=post)
        context.emit('request', first)
        context.emit('requestfailed', first)
        first_sequence = capture._observations[-1]['sequence']
        assert capture.masa_failed_seed_sequences(grid_url) == {first_sequence}
        assert capture.masa_seed_reacquire_pending(grid_url)
        second = Request(page, url=grid_url, post=post)
        context.emit('request', second)
        context.emit('requestfailed', second)
        assert 'request-failed' in capture._reasons
        assert capture.masa_failed_seed_sequences(grid_url) == {first_sequence}
        assert not capture.masa_seed_reacquire_pending(grid_url)
        assert not capture.begin_masa_seed_reacquire(grid_url)
        result = capture.drain()
        assert result['complete'] is False and 'request-failed' in result['reasons']


def test_late_direct_dispatch_failed_masa_page_poisons_without_quarantine(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    selected = record()
    selected['meta']['Jenis Pajak'] = 'PPh Unifikasi'
    grid_url = ORIGIN + '/returnsheet/api/loadwtr/attachment-i-grid'
    post = {'ReturnSheetRecordId': RECORD, 'First': 10, 'Rows': 10, 'Filters': []}
    with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path,
                                  ordinal=7, masa_api_first='unifikasi') as capture:
        capture.bind_detail_page(page)
        capture._masa_dispatch_active = 1
        direct = Request(page, url=grid_url, post=post)
        context.emit('request', direct)
        # The dispatch depth closes before the late failure callback arrives.
        capture._masa_dispatch_active = 0
        context.emit('requestfailed', direct)
        assert 'request-failed' in capture._reasons
        assert capture.masa_failed_seed_sequences(grid_url) == set()
        assert grid_url in capture._masa_direct_sequences
        result = capture.drain()
        assert result['complete'] is False and 'request-failed' in result['reasons']


def test_successful_natural_seed_then_failed_duplicate_poisons(tmp_path):
    module, context, page, selected, grid_url, post = _masa_seed_case()
    with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path,
                                  ordinal=7, masa_api_first='unifikasi') as capture:
        capture.bind_detail_page(page)
        first = Request(page, url=grid_url, post=post)
        context.emit('request', first)
        response = Response(first, b'{}', status=200, content_type='application/json')
        context.emit('response', response)
        context.emit('requestfinished', first)
        assert capture.masa_failed_seed_sequences(grid_url) == set()
        duplicate = Request(page, url=grid_url, post=post)
        context.emit('request', duplicate)
        context.emit('requestfailed', duplicate)
        assert 'request-failed' in capture._reasons
        assert capture.masa_failed_seed_sequences(grid_url) == set()
        assert not capture.masa_seed_reacquire_pending(grid_url)
        result = capture.drain()
        assert result['complete'] is False and 'request-failed' in result['reasons']


def test_late_failure_after_consumed_masa_seed_poisons(tmp_path):
    module, context, page, selected, grid_url, post = _masa_seed_case()
    with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path,
                                  ordinal=7, masa_api_first='unifikasi') as capture:
        capture.bind_detail_page(page)
        first = Request(page, url=grid_url, post=post)
        context.emit('request', first)
        context.emit('requestfailed', first)
        first_sequence = capture._observations[-1]['sequence']
        capture._masa_consumed_seeds.setdefault(grid_url, set()).add(first_sequence)
        assert not capture.masa_seed_reacquire_pending(grid_url)
        late = Request(page, url=grid_url, post=post)
        context.emit('request', late)
        context.emit('requestfailed', late)
        assert 'request-failed' in capture._reasons
        assert capture.masa_failed_seed_sequences(grid_url) == {first_sequence}
        result = capture.drain()
        assert result['complete'] is False and 'request-failed' in result['reasons']


def test_unconsumed_failed_masa_seed_poisons_drain(tmp_path):
    module, context, page, selected, grid_url, post = _masa_seed_case()
    with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path,
                                  ordinal=7, masa_api_first='unifikasi') as capture:
        capture.bind_detail_page(page)
        failed = Request(page, url=grid_url, post=post)
        context.emit('request', failed)
        context.emit('requestfailed', failed)
        assert 'request-failed' not in capture._reasons
        result = capture.drain()
        assert result['complete'] is False and 'request-failed' in result['reasons']


def test_consumed_failed_masa_seed_allows_complete_drain(tmp_path):
    module, context, page, selected, grid_url, post = _masa_seed_case()
    with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path,
                                  ordinal=7, masa_api_first='unifikasi') as capture:
        capture.bind_detail_page(page)
        failed = Request(page, url=grid_url, post=post)
        context.emit('request', failed)
        context.emit('requestfailed', failed)
        failed_sequence = capture._observations[-1]['sequence']
        # acquire_masa_grid marks this only after packet and inventory verification.
        capture._masa_consumed_seeds.setdefault(grid_url, set()).add(failed_sequence)
        result = capture.drain()
        assert result['complete'] is True
        assert 'request-failed' not in result['reasons']
        assert result['counts']['failed'] == 1


def test_wait_masa_seed_does_not_accept_in_flight_none_status():
    module = capture_module()
    grid_url = ORIGIN + '/returnsheet/api/loadwtr/attachment-i-grid'
    post = {'ReturnSheetRecordId': RECORD, 'First': 0, 'Rows': 10, 'Filters': []}
    observations = [
        [{'url': grid_url, 'method': 'POST', 'sequence': 2, 'status': None,
          'request_json': post}],
        [{'url': grid_url, 'method': 'POST', 'sequence': 2, 'status': 200,
          'request_json': post}],
    ]
    fake = SimpleNamespace(
        _reasons=[],
        _bound=SimpleNamespace(wait_for_timeout=lambda milliseconds: None),
        _cancel=lambda callback=None: None,
        _verify_binding=lambda: None,
        request_observations=lambda: observations.pop(0),
        masa_failed_seed_sequences=lambda endpoint: {1},
        _masa_reacquired_sequences={},
    )
    assert module.DetailJsonCapture.wait_masa_seed(
        fake, grid_url, after_sequence=1, deadline=float('inf')) is True
    assert observations == []


@pytest.mark.parametrize('path,method,raw,status,role,category', [
    pytest.param('/returnsheet/api/prefillreturnsheet/corporate-income?fixture=fixture-private-query', 'POST',
                 b'fixture-private-body', 200, 'corporate_primary', 'syntax', id='syntax'),
    pytest.param('/returnsheet/api/loadcit/l3-table-b-grid', 'POST',
                 b'{"fixture-private-body":NaN}', 502, 'corporate_load', 'strict_policy', id='nan'),
    pytest.param('/returnsheet/api/loadcit/l4-table-a-grid/footer', 'POST',
                 b'{"fixture-private-body":Infinity}', 200, 'corporate_load', 'strict_policy', id='infinity'),
    pytest.param('/referencedata/api/currentreferencedata/id-ID/CIT_TAX_RATE', 'GET',
                 b'\xff', 200, 'corporate_reference', 'encoding', id='encoding'),
    pytest.param('/returnsheet/api/prefillreturnsheet/getinfotin', 'POST',
                 b'{"fixture-private-body":0,"fixture-private-body":1}', 400, 'corporate_tin_lookup',
                 'strict_policy', id='duplicate-key'),
    pytest.param('/returnsheet/api/fixture-private-route?fixture=/returnsheet/api/prefillreturnsheet/corporate-income',
                 'POST',
                 b'{"text":"{\\"fixture-private-body\\":0,\\"fixture-private-body\\":1}"}',
                 200, 'other', 'privacy_inspection', id='privacy-inspection'),
    pytest.param('/returnsheet/api/prefillreturnsheet/nvat', 'POST',
                 b'{"fixture-private-body":[[]]}', 200, 'ppn_primary', 'nesting', id='nesting'),
    pytest.param('/returnsheet/api/fixture-private-route', 'POST',
                 b'9' * 5_000, 200, 'other', 'decoder_value', id='integer-limit'),
])
def test_invalid_json_is_not_saved_and_logs_only_safe_categories(
        tmp_path, monkeypatch, path, method, raw, status, role, category):
    from spt_desktop import diagnostics
    from test_diagnostics import records

    module = capture_module()
    if category == 'nesting':
        decode = module._json

        def decode_with_recursion_failure(value):
            if value == raw:
                raise RecursionError('fixture-private-decoder-error')
            return decode(value)

        monkeypatch.setattr(module, '_json', decode_with_recursion_failure)
    context = Context()
    page = Page(context, DETAIL_URL)
    selected = record()
    selected['meta']['Jenis Pajak'] = 'PPh Badan'
    selected['source_fields'] = {'TaxTypeCode': 'ICT_RCIT', 'ReturnSheetTypeCode': 'ICT_RCITR'}
    with diagnostics.session(tmp_path, 'worker', level='INFO') as log:
        with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path, ordinal=7) as capture:
            response = exchange(context, page, url=ORIGIN + path, method=method, raw=raw, status=status)
            capture.bind_detail_page(page)
            result = capture.drain()
        assert log.flush()
    assert response.reads == 1
    manifest = stored(tmp_path, result)
    assert manifest['responses'] == []
    assert manifest['complete'] is False
    assert manifest['reasons'] == ['invalid-json']
    assert not list(tmp_path.rglob('response-*.json'))
    entries = records(tmp_path)
    warning, = [row for row in entries if row['event'] == 'json.response_rejected']
    assert warning['level'] == 'WARNING'
    assert warning['failed_endpoint_role'] == role
    assert warning['json_response_http_status'] == status
    assert warning['json_response_error_category'] == category
    assert 'error' not in warning
    log_text = json.dumps(entries)
    assert ORIGIN not in log_text
    assert 'fixture-private-' not in log_text
    assert TAXPAYER not in log_text
    assert RECORD not in log_text


@pytest.mark.parametrize('content_type', ['text/html', 'application/pdf'])
def test_non_json_responses_are_not_read_into_detail_json_capture(tmp_path, content_type):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page, content_type=content_type)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and response.reads == 0


def test_same_shape_listing_body_is_excluded_by_source_not_used_as_detail(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    raw = json.dumps({'IsSuccessful': True, 'Payload': {'Data': [{'RecordId': RECORD}], 'TotalRecords': 1}}).encode('utf-8')
    with new_capture(module, context, page, tmp_path) as capture:
        listing = exchange(context, page, raw=raw, url=ORIGIN + '/returnsheet/api/returnsheetssubmitted')
        detail = exchange(context, page, raw=raw)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert listing.reads == 0 and detail.reads == 1
        assert len(result['responses']) == 1 and result['responses'][0]['url'] == API_URL
        assert result['responses'][0]['identity_validated'] is False


def test_safe_ancillary_http_error_preserves_observation_not_fake_identity(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    raw = b'{"IsSuccessful":false,"ErrorCode":0,"Payload":null}'
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page, raw=raw, status=400)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert result['responses'][0]['status'] == 400
        assert result['responses'][0]['identity_validated'] is False
        assert (tmp_path / result['responses'][0]['relative_path']).read_bytes() == raw


@pytest.mark.parametrize('bad', ['url', 'context', 'opener'])
def test_unowned_or_wrong_record_detail_cannot_be_bound(tmp_path, bad):
    module = capture_module()
    from coretax_json import JsonSafetyError
    context = Context()
    page = Page(context)
    detail = Page(context, DETAIL_URL, opener=page)
    if bad == 'url':
        detail.url = DETAIL_URL.replace(RECORD, 'foreign-record')
    elif bad == 'context':
        detail = Page(Context(), DETAIL_URL, opener=page)
    else:
        detail = Page(context, DETAIL_URL, opener=None)
    with pytest.raises(JsonSafetyError):
        with new_capture(module, context, page, tmp_path) as capture:
            capture.bind_detail_page(detail)
    assert not any(context.listeners.values()) and not any(page.listeners.values())


def test_binding_drift_before_drain_fails_closed_without_reading_body(tmp_path):
    # Binding loss voids JSON custody only: drain returns an incomplete
    # manifest (caller falls back to DOM) and never reads the body.
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        capture.bind_detail_page(page)
        page.url = DETAIL_URL.replace(RECORD, 'foreign-record')
        result = capture.drain()
    assert response.reads == 0 and not any(context.listeners.values())
    assert result['complete'] is False and 'binding-lost' in result['reasons']
    assert result['responses'] == []


@pytest.mark.parametrize('boundary', ['early', 'mid-drain', 'final'])
def test_binding_loss_with_observed_component_contradiction_stays_fatal(tmp_path, boundary):
    module = capture_module()
    from coretax_json import JsonSafetyError
    context = Context()
    page = Page(context, DETAIL_URL)
    lost_url = DETAIL_URL.replace(RECORD, 'foreign-record')
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        capture.bind_detail_page(page)
        if boundary == 'early':
            capture._component_invalid = True
            page.url = lost_url
        else:
            original_process = capture._process
            def process(entry, deadline, check_cancel, **kwargs):
                if boundary == 'mid-drain':
                    capture._component_invalid = True
                    page.url = lost_url
                raw = original_process(entry, deadline, check_cancel, **kwargs)
                if boundary == 'final':
                    capture._component_invalid = True
                    page.url = lost_url
                return raw
            capture._process = process
        with pytest.raises(JsonSafetyError, match='component lifetime changed'):
            capture.drain()
    assert not any(context.listeners.values()) and not list(tmp_path.rglob('manifest.json'))
    assert response.reads == (1 if boundary == 'final' else 0)


def test_request_observations_without_binding_raises_binding_lost(tmp_path):
    module = capture_module()
    from coretax_json import BindingLostError
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        with pytest.raises(BindingLostError):
            capture.request_observations()


def test_drain_loop_top_binding_loss_marks_pending_partial(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    lost_url = DETAIL_URL.replace(RECORD, 'foreign-record')
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page, finish=False)
        capture.bind_detail_page(page)
        calls = []
        def cancel():
            calls.append(True)
            if len(calls) == 2:
                page.url = lost_url
        capture.check_cancel = cancel
        result = capture.drain()
    assert response.reads == 0
    assert result['complete'] is False and 'binding-lost' in result['reasons']
    assert result['counts']['pending'] == 1 and result['responses'] == []


def test_drain_wait_failure_with_binding_loss_marks_partial(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    lost_url = DETAIL_URL.replace(RECORD, 'foreign-record')
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page, finish=False)
        capture.bind_detail_page(page)
        def wait_fail(milliseconds):
            page.url = lost_url
            raise RuntimeError('synthetic page closed during wait')
        page.wait_for_timeout = wait_fail
        result = capture.drain()
    assert response.reads == 0
    assert result['complete'] is False and 'binding-lost' in result['reasons']
    assert result['counts']['pending'] == 1 and result['responses'] == []


def test_drain_process_binding_loss_marks_pending_partial(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    lost_url = DETAIL_URL.replace(RECORD, 'foreign-record')
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        capture.bind_detail_page(page)
        original_process = capture._process
        def process(entry, deadline, check_cancel, **kwargs):
            page.url = lost_url
            return original_process(entry, deadline, check_cancel, **kwargs)
        capture._process = process
        result = capture.drain()
    assert response.reads == 0
    assert result['complete'] is False and 'binding-lost' in result['reasons']
    assert result['counts']['pending'] == 1 and result['responses'] == []


def test_drain_final_observation_binding_loss_marks_partial(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    lost_url = DETAIL_URL.replace(RECORD, 'foreign-record')
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        capture.bind_detail_page(page)
        def lose_binding(script):
            page.url = lost_url
            return None
        page.evaluate = lose_binding
        result = capture.drain()
    assert response.reads == 1
    assert result['complete'] is False and 'binding-lost' in result['reasons']
    assert len(result['responses']) == 1


def test_drain_post_observation_binding_loss_marks_partial(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    lost_url = DETAIL_URL.replace(RECORD, 'foreign-record')
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        capture.bind_detail_page(page)
        original_final = capture._final_lifetimes
        def final_lifetimes(*args, **kwargs):
            result = original_final(*args, **kwargs)
            page.url = lost_url
            return result
        capture._final_lifetimes = final_lifetimes
        result = capture.drain()
    assert response.reads == 1
    assert result['complete'] is False and 'binding-lost' in result['reasons']
    assert len(result['responses']) == 1


def test_incomplete_non_binding_custody_still_resolves_bodies(tmp_path):
    # Other incompleteness (e.g. a later body-read failure) keeps custody,
    # hash and privacy checks plus negative identity validation over the
    # previously accepted packets.
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert result['complete'] is True
        capture._result = {**result, 'complete': False}
        capture._reasons.append('body-read-failed')
        bodies = list(capture.iter_bodies())
    assert len(bodies) == 1 and bodies[0]['body'] == RAW


def test_binding_lost_after_accepted_body_still_resolves_held_bytes(tmp_path):
    # A body accepted during drain, followed by binding loss, stays
    # resolvable for negative-only validation. Native eligibility remains
    # false: resolving refused custody never grants projection.
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page)
        capture.bind_detail_page(page)
        # Simulate accepted-then-lost: drain fully, then lose binding and
        # mark the manifest incomplete as drain() would on late loss.
        result = capture.drain()
        assert result['complete'] is True and len(result['responses']) == 1
        capture._result = {**capture._result, 'complete': False}
        capture._reasons.append('binding-lost')
        bodies = list(capture.iter_bodies())
    assert len(bodies) == 1 and bodies[0]['body'] == RAW
    assert bodies[0]['context']['url'] == API_URL


def test_body_read_failure_is_partial_secret_free_and_cleans_up(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        def fail():
            raise RuntimeError('fixture-sensitive-marker from driver')
        response.on_read = fail
        capture.bind_detail_page(page)
        result = capture.drain()
        assert not result['responses'] and result['complete'] is False
        assert 'body-read-failed' in result['reasons']
    assert not any(context.listeners.values())
    assert all(b'fixture-sensitive-marker' not in p.read_bytes() for p in tmp_path.rglob('*') if p.is_file())


def test_stop_before_enter_leaves_no_listeners_or_attempt_files(tmp_path):
    module = capture_module()
    class FixtureStop(Exception):
        pass
    def stop():
        raise FixtureStop('fixture-stop')
    context = Context()
    page = Page(context)
    with pytest.raises(FixtureStop):
        with new_capture(module, context, page, tmp_path, check_cancel=stop):
            pytest.fail('Stop must precede listener installation')
    assert not any(context.listeners.values()) and not list(tmp_path.iterdir())


def test_stop_before_drain_reads_no_body_and_detaches_listeners(tmp_path):
    module = capture_module()
    class FixtureStop(Exception):
        pass
    def stop():
        raise FixtureStop('fixture-stop')
    context = Context()
    page = Page(context, DETAIL_URL)
    with pytest.raises(FixtureStop):
        with new_capture(module, context, page, tmp_path) as capture:
            response = exchange(context, page)
            capture.bind_detail_page(page)
            capture.drain(stop)
    assert response.reads == 0 and not any(context.listeners.values())


def test_stop_after_driver_body_read_never_persists_that_body(tmp_path):
    module = capture_module()
    class FixtureStop(Exception):
        pass
    stopped = [False]
    def check():
        if stopped[0]:
            raise FixtureStop('fixture-stop')
    context = Context()
    page = Page(context, DETAIL_URL)
    with pytest.raises(FixtureStop):
        with new_capture(module, context, page, tmp_path) as capture:
            response = exchange(context, page)
            response.on_read = lambda: stopped.__setitem__(0, True)
            capture.bind_detail_page(page)
            capture.drain(check)
    assert response.reads == 1 and not any(context.listeners.values())
    assert all(p.name == 'manifest.json' for p in tmp_path.rglob('*') if p.is_file())


def test_close_is_idempotent_and_removes_only_capture_owned_listeners(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    observed = []
    external = lambda item: observed.append(item)
    context.on('response', external)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        capture.bind_detail_page(page)
        capture.drain()
    capture.close()
    assert context.listeners['response'] == [external]
    assert observed == [response]
    assert all(not callbacks for event, callbacks in context.listeners.items() if event != 'response')
    assert not any(page.listeners.values())


def test_drain_without_verified_detail_binding_refuses_body_read(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        result = capture.drain()
    assert response.reads == 0 and not any(context.listeners.values())
    assert result['complete'] is False and 'binding-lost' in result['reasons']
    assert result['responses'] == []


def test_completed_response_wrappers_are_released_after_drain(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        response = exchange(context, page)
        request = response.request
        response_ref = weakref.ref(response)
        request_ref = weakref.ref(request)
        capture.bind_detail_page(page)
        result = capture.drain()
        # Break only the fixture's driver back-reference so the assertion does
        # not depend on whether cyclic collection can run at this point.
        request._response = None
        del request, response
        assert response_ref() is None, 'Processed driver responses must not accumulate in capture state'
        assert request_ref() is None, 'Processed driver requests must not accumulate in capture state'
        assert result['responses'] and all('body' not in d and 'payload' not in d for d in result['responses'])


def test_iter_bodies_is_lazy_lossless_and_rejects_changed_next_file(tmp_path):
    module = capture_module()
    from coretax_json import JsonSafetyError
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page)
        exchange(context, page, raw=b'{"IsSuccessful":true,"Payload":{"Amount":0}}')
        capture.bind_detail_page(page)
        result = capture.drain()
        second = tmp_path / result['responses'][1]['relative_path']
        second.write_bytes(b'{"foreign":"changed-after-drain"}')
        stream = capture.iter_bodies()
        assert iter(stream) is stream
        first = next(stream)
        assert first['body'] == RAW
        assert first['payload']['Payload']['ReturnSheetRecordIdentifier'] == RECORD
        assert first['context']['sha256'] == hashlib.sha256(RAW).hexdigest()
        with pytest.raises(JsonSafetyError, match='Private response bytes changed'):
            next(stream)


def test_iter_bodies_sanitizes_reference_read_error(tmp_path, monkeypatch):
    module = capture_module()
    from coretax_json import JsonSafetyError
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page)
        capture.bind_detail_page(page)
        capture.drain()

        def denied(_path):
            raise PermissionError('synthetic private path')

        monkeypatch.setattr(module, 'locked_file', denied)
        with pytest.raises(JsonSafetyError, match='Private capture references cannot be safely resolved') as exc:
            next(capture.iter_bodies())
        assert exc.value.__suppress_context__ is True
        assert 'synthetic private path' not in str(exc.value)


def test_stop_during_lazy_iteration_does_not_read_next_body(tmp_path):
    module = capture_module()
    class FixtureStop(Exception):
        pass
    context = Context()
    page = Page(context, DETAIL_URL)
    with new_capture(module, context, page, tmp_path) as capture:
        exchange(context, page)
        capture.bind_detail_page(page)
        result = capture.drain()
        stopped = [False]
        def check():
            if stopped[0]:
                raise FixtureStop('fixture-stop')
        stream = capture.iter_bodies(check)
        stopped[0] = True
        (tmp_path / result['responses'][0]['relative_path']).write_bytes(b'changed')
        with pytest.raises(FixtureStop):
            next(stream)


def test_attempt_paths_never_overwrite_previous_evidence(tmp_path):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    manifests = []
    for raw in (RAW, b'{"Payload":{"Amount":0}}'):
        with new_capture(module, context, page, tmp_path) as capture:
            exchange(context, page, raw=raw)
            capture.bind_detail_page(page)
            result = capture.drain()
            manifests.append(result['manifest'])
    assert manifests[0] != manifests[1]
    saved = [stored(tmp_path, {'manifest': p}) for p in manifests]
    assert [len(item['responses']) for item in saved] == [1, 1]
    assert [(tmp_path / item['responses'][0]['relative_path']).read_bytes() for item in saved] == [RAW, b'{"Payload":{"Amount":0}}']


@pytest.mark.parametrize('ordinal', [1, 7, 23])
def test_numeric_ordinal_controls_only_private_namespace(tmp_path, ordinal):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    with module.DetailJsonCapture(context, page, record(), list(SCOPE), tmp_path, ordinal=ordinal) as capture:
        exchange(context, page)
        capture.bind_detail_page(page)
        result = capture.drain()
        manifest = Path(result['manifest'])
        assert manifest.parts[:3] == ('returns', 'json', f'{ordinal:04d}')
        assert RECORD not in str(manifest) and TAXPAYER not in str(manifest)
        saved = json.loads((tmp_path / manifest).read_text(encoding='utf-8'))
        assert (tmp_path / saved['responses'][0]['relative_path']).read_bytes() == RAW


@pytest.mark.parametrize('ordinal', [0, -1, True, '../escape', '0000000000000001'])
def test_invalid_ordinal_is_not_normalized_into_a_private_path(tmp_path, ordinal):
    module = capture_module()
    from coretax_json import JsonSafetyError
    context = Context()
    page = Page(context)
    with pytest.raises(JsonSafetyError):
        with module.DetailJsonCapture(context, page, record(), list(SCOPE), tmp_path, ordinal=ordinal):
            pytest.fail('Invalid ordinal must fail before listener installation or writes')
    assert not any(context.listeners.values()) and not list(tmp_path.iterdir())


@pytest.mark.parametrize('scope', [
    ['0000000000000001', 2024, 'period'],
    ['0000000000000002', 2024, 'submission'],
])
def test_valid_scope_values_are_preserved_in_private_manifest(tmp_path, scope):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    item = record()
    item['meta']['Tanggal Submit SPT'] = '01-01-2024'
    with module.DetailJsonCapture(context, page, item, scope, tmp_path, ordinal=7) as capture:
        exchange(context, page)
        capture.bind_detail_page(page)
        result = capture.drain()
        assert stored(tmp_path, result)['scope'] == scope
        assert result['record_id'] == RECORD


@pytest.mark.parametrize('scope', [None, ['0000000000000001', 2024],
                                   ['1', 2024, 'period'],
                                   ['0000000000000001', True, 'period'],
                                   ['0000000000000001', 2024, 'posted']])
def test_invalid_scope_is_not_repaired_or_persisted(tmp_path, scope):
    module = capture_module()
    from coretax_json import JsonSafetyError
    context = Context()
    page = Page(context)
    with pytest.raises(JsonSafetyError):
        with module.DetailJsonCapture(context, page, record(), scope, tmp_path, ordinal=7):
            pytest.fail('Invalid scope must not be normalized or registered')
    assert not any(context.listeners.values()) and not list(tmp_path.iterdir())


def test_folder_traversal_is_rejected_before_capture(tmp_path):
    module = capture_module()
    from coretax_json import JsonSafetyError
    context = Context()
    page = Page(context)
    folder = tmp_path / 'nested' / '..' / 'escape'
    with pytest.raises(JsonSafetyError):
        with new_capture(module, context, page, folder):
            pytest.fail('Traversal must not be normalized away')
    assert not any(context.listeners.values())


def test_native_junction_cannot_redirect_private_capture(tmp_path):
    module = capture_module()
    from coretax_json import JsonSafetyError
    outside = tmp_path / 'outside'
    outside.mkdir()
    job = tmp_path / 'job'
    job.mkdir()
    target = job / 'returns'
    result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(target), str(outside)], capture_output=True, text=True)
    assert result.returncode == 0, 'Windows runner must create the controlled junction fixture'
    context = Context()
    page = Page(context)
    with pytest.raises(JsonSafetyError):
        with new_capture(module, context, page, job):
            pytest.fail('Capture must reject a linked private ancestor')
    assert not list(outside.iterdir()) and not any(context.listeners.values())


@pytest.mark.parametrize('popup', [False, True])
def test_real_initial_prefill_before_view_returns_is_bound_and_list_observer_unpolluted(tmp_path, popup):
    module = capture_module()
    import coretax_browser as driver
    from playwright.sync_api import sync_playwright
    assert 'json_capture' in inspect.signature(driver.open_return_readonly).parameters
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='msedge', headless=True,
                                             args=['--disable-blink-features=AutomationControlled'])
        context = browser.new_context()
        html = '<script>fetch("' + API_URL + '",{method:"POST"}).then(r=>r.json()).then(()=>document.body.dataset.ready="yes");</script><h1>Fixture detail</h1>'
        action = 'window.open("' + DETAIL_URL + '")' if popup else 'location.href="' + DETAIL_URL + '"'
        listing = '<table><tbody><tr><td><button id="ViewButton" onclick=\'' + action + '\'>View</button></td></tr></tbody></table>'
        def route(request_route):
            url = request_route.request.url
            if url == LIST_URL:
                request_route.fulfill(body=listing, content_type='text/html')
            elif url == DETAIL_URL:
                request_route.fulfill(body=html, content_type='text/html')
            elif url == API_URL:
                request_route.fulfill(body=RAW, content_type='application/json')
            else:
                request_route.abort()
        context.route('**/*', route)
        page = context.new_page()
        page.goto(LIST_URL)
        observer = driver.ListObserver(page)
        try:
            with new_capture(module, context, page, tmp_path) as capture:
                row = page.locator('tbody tr').first
                detail, is_popup, _ = driver.open_return_readonly(page, row, TAXPAYER, RECORD, json_capture=capture)
                detail.wait_for_function('document.body.dataset.ready === "yes"')
                result = capture.drain()
                assert result['complete'] is True and result['counts']['accepted'] == 1
                assert observer.sequence == 0 and observer.latest is None
                assert is_popup is popup
                saved = stored(tmp_path, result)
                assert (tmp_path / saved['responses'][0]['relative_path']).read_bytes() == RAW
                assert saved['detail_url'] == DETAIL_URL
        finally:
            observer.close()
            context.close()
            browser.close()

@pytest.mark.parametrize('suffix,role', [
    ('loadwtr/list-i-bpu-grid', 'unifikasi_list_i_bpu'),
    ('loadwtr/list-i-bpnr-grid', 'unifikasi_list_i_bpnr'),
    ('loadwtr/list-ii-sp-grid', 'unifikasi_list_ii_sp'),
    ('loadwtr/list-ii-cy-grid', 'unifikasi_list_ii_cy'),
    ('loadwtr/attachment-i-grid', 'unifikasi_attachment_i'),
    ('prefillreturnsheet/withholding-tax', 'unifikasi_primary'),
    ('prefillreturnsheet/nvat', 'ppn_primary'),
    ('loadndvat/la1-grid', 'ppn_la1'),
    ('loadndvat/la2-grid', 'ppn_la2'),
    ('loadndvat/lb1-grid', 'ppn_lb1'),
    ('loadndvat/lb2-grid', 'ppn_lb2'),
    ('loadndvat/lb3-grid', 'ppn_lb3'),
    ('loadndvat/lc-grid', 'ppn_lc'),
    ('loadndvat/lc-grid/footer', 'ppn_lc_footer'),
    ('prefillreturnsheet/article-2126', 'pph21_primary'),
    ('loadarticle2126/branchid-summary-grid', 'pph21_branch_summary'),
    ('synthetic-private-path', 'other'),
    ('loadndvat/la1-grid/synthetic-private-path', 'other'),
    ('reference', 'masa_reference'),
])
def test_failed_request_logs_only_fixed_endpoint_role(tmp_path, suffix, role):
    from spt_desktop import diagnostics
    from test_diagnostics import records
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    root = tmp_path / 'logs'
    with diagnostics.session(root, 'worker') as log:
        selected = record()
        selected['meta']['Jenis Pajak'] = (
            'PPh Unifikasi' if role.startswith('unifikasi_') or suffix == 'reference'
            else 'PPh Pasal 21/26' if role.startswith('pph21_') else 'PPN')
        url = module.UNIFIKASI_REFERENCE_URL if suffix == 'reference' else ORIGIN + '/returnsheet/api/' + suffix
        method = 'GET' if suffix == 'reference' else 'POST'
        with module.DetailJsonCapture(context, page, selected, list(SCOPE), tmp_path, ordinal=7) as capture:
            request = Request(page, url=url, method=method)
            context.emit('request', request)
            request.failure = 'fixture-sensitive-marker'
            context.emit('requestfailed', request)
            capture.bind_detail_page(page)
            result = capture.drain()
            assert result['complete'] is False and 'request-failed' in result['reasons']
        assert log.flush()
    failures = [e for e in records(root) if e['event'] == 'json.request_failed']
    assert [e['failed_endpoint_role'] for e in failures] == [role]
    assert all('fixture-sensitive-marker' not in f.read_text(encoding='utf-8')
               and url not in f.read_text(encoding='utf-8')
               and 'synthetic-private-path' not in f.read_text(encoding='utf-8') for f in root.glob('*.jsonl'))



@pytest.mark.parametrize('mode', ['pending', 'deadline', 'duplicate', 'redirected',
    'failed', 'non200', 'already_consumed', 'oversized_declared', 'oversized_actual'])
def test_native_take_packet_requires_unique_finished_bounded_original(tmp_path, monkeypatch, mode):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    clock(module, context, monkeypatch)
    query = {'ReturnSheetRecordId': RECORD, 'First': 0, 'Rows': 10}
    raw = b' ' * (4 * 1024 * 1024 + 1) if mode.startswith('oversized') else RAW
    with new_capture(module, context, page, tmp_path) as capture:
        capture.bind_detail_page(page)
        response = exchange(context, page, raw=raw, post=query,
            finish=mode not in ('pending', 'deadline'),
            status=500 if mode == 'non200' else 200,
            declared='1' if mode == 'oversized_actual' else None)
        if mode == 'pending':
            def finish():
                response.request.finished = True
                context.emit('requestfinished', response.request)
            context.on_pump = finish
        elif mode == 'duplicate':
            exchange(context, page, post=query)
        elif mode == 'redirected':
            response.request.redirected_to = Request(page)
        elif mode == 'failed':
            context.emit('requestfailed', response.request)
        elif mode == 'already_consumed':
            assert capture._l3b_take_packet(API_URL, query, 'POST', 1, None) == RAW
        before = len(capture._responses)
        result = capture._l3b_take_packet(API_URL, query, 'POST', 1, None)
        if mode == 'pending':
            assert result == RAW and response.reads == 1
            assert len(capture._responses) == before + 1
            manifest = capture.drain()
            assert manifest['complete']
            assert (tmp_path / manifest['responses'][0]['relative_path']).read_bytes() == RAW
        else:
            assert result is None and len(capture._responses) == before
            assert response.reads == (1 if mode in ('already_consumed', 'oversized_actual') else 0)
            if mode.startswith('oversized'):
                assert 'body-size-limit' in capture._reasons
            if mode == 'deadline':
                assert context.ticks >= 1


@pytest.fixture
def l3b_catalog_capture(tmp_path, monkeypatch):
    from coretax_json import CORPORATE_L3_REFERENCE_URLS

    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    clock(module, context, monkeypatch)
    selected = record()
    selected['meta']['Jenis Pajak'] = 'PPh Badan'
    selected['source_fields'] = {'TaxTypeCode': 'ICT_RCIT', 'ReturnSheetTypeCode': 'ICT_RCITR'}
    url = CORPORATE_L3_REFERENCE_URLS['TAX_TYPE_BY_OTHER_PARTIES']
    with module.DetailJsonCapture(context, page, selected, SCOPE, tmp_path,
                                  ordinal=7, l3b_api_first=True) as capture:
        capture.bind_detail_page(page)
        yield module, capture, context, page, url


@pytest.mark.parametrize('mode', ['identical', 'changed', 'late'])
def test_l3b_catalog_preserves_original_responses(tmp_path, l3b_catalog_capture, mode):
    module, capture, context, page, url = l3b_catalog_capture
    original = b'{"IsSuccessful":true,"Payload":{"Details":[]}}'
    first = exchange(context, page, url=url, method='GET', raw=original)
    if mode == 'late':
        first.on_read = lambda: exchange(context, page, url=url, method='GET', raw=original)
    else:
        # Equal decoded JSON with different bytes is a changed snapshot.
        second = original + b'\n' if mode == 'changed' else original
        exchange(context, page, url=url, method='GET', raw=second)

    if mode == 'changed':
        with pytest.raises(module.JsonSafetyError, match='catalog snapshot changed'):
            capture._l3b_take_catalog(1, None)
    else:
        assert capture._l3b_take_catalog(1, None) == (None if mode == 'late' else original)

    manifest = capture.drain()
    assert manifest['complete'] is True
    responses = sorted(manifest['responses'], key=lambda item: item['sequence'])
    assert [item['sequence'] for item in responses] == [1, 2]
    assert [(tmp_path / item['relative_path']).read_bytes() for item in responses] == [
        original, original + b'\n' if mode == 'changed' else original]


def test_l3b_catalog_waits_only_until_deadline_without_observation(l3b_catalog_capture):
    _, capture, context, _, _ = l3b_catalog_capture
    assert capture._l3b_take_catalog(1, None) is None
    assert 1 <= context.ticks < 1.01
    assert not capture.drain()['responses']


@pytest.mark.parametrize(('status', 'first_reads'), [(500, 1), (403, 0)])
def test_l3b_catalog_refuses_failed_original(l3b_catalog_capture, status, first_reads):
    _, capture, context, page, url = l3b_catalog_capture
    first = exchange(context, page, url=url, method='GET')
    failed = exchange(context, page, url=url, method='GET', status=status)

    assert capture._l3b_take_catalog(1, None) is None
    assert first.reads == first_reads
    assert failed.reads == 0
    if status == 403:
        assert 'authorization-rejected' in capture.drain()['reasons']


def test_native_take_packet_rejects_missing_response_metadata(tmp_path, monkeypatch):
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    clock(module, context, monkeypatch)
    with new_capture(module, context, page, tmp_path) as capture:
        capture.bind_detail_page(page)
        req = Request(page, post={'ReturnSheetRecordId': RECORD})
        context.emit('request', req)
        req.finished = True
        context.emit('requestfinished', req)
        entry = capture._requests[req]
        assert capture._process(entry, 1, None) is None
        assert 'response-metadata-unavailable' in capture._reasons
        assert capture._responses == []


def test_native_take_packet_refuses_contradictory_earlier_success(tmp_path, monkeypatch):
    """A retry may only trail failed attempts: a finished 200 for the same
    query between the reported failure and the matched packet contradicts the
    transport's failure reply and refuses custody."""
    module = capture_module()
    context = Context()
    page = Page(context, DETAIL_URL)
    clock(module, context, monkeypatch)
    query = {'ReturnSheetRecordId': RECORD, 'First': 0, 'Rows': 10}
    with new_capture(module, context, page, tmp_path) as capture:
        capture.bind_detail_page(page)
        exchange(context, page, raw=RAW, post=query, finish=True, status=500)
        exchange(context, page, raw=RAW, post=query, finish=True, status=200)
        exchange(context, page, raw=RAW, post=query, finish=True, status=200)
        sequences = sorted(entry['sequence'] for entry in capture._requests.values())
        failed_seq, ok_seq, later_seq = sequences
        # The legit retry: the matched 200 directly trails the failed attempt.
        assert capture._l3b_take_packet(API_URL, query, 'POST', 1, None,
                                        sequence=ok_seq, history_after=failed_seq) == RAW
        # A second 200 observed between the failure and the later packet means
        # the transport's failure reply was already contradicted.
        assert capture._l3b_take_packet(API_URL, query, 'POST', 1, None,
                                        sequence=later_seq, history_after=failed_seq) is None
