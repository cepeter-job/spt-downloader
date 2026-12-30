"""Bounded in-page batch transport over the reviewed single-request JS."""
import json
import time

import pytest

from support_isolated_browser import browser as browser, context as context
from coretax_portal_request import (CORETAX_BROWSER_REQUEST, CORETAX_BROWSER_REQUEST_BATCH,
                                    CORETAX_ORIGIN, CORETAX_SESSION_PREFIX)

_PAGE_URL = f'{CORETAX_ORIGIN}/returnsheets/id-ID/synthetic-batch'
_FOREIGN_URL = 'https://synthetic-invalid.example/synthetic-batch'

_TOKEN_JS = """() => sessionStorage.setItem(
    'cats-angular-clientuser:synthetic',
    JSON.stringify({token_type:'Bearer', access_token:'synthetic-token', expires_at:4102444800})
)"""


def _serve(context, page_url, api):
    """Serve the synthetic host page and fulfill each registered API path."""
    def route_all(route):
        request = route.request
        if request.url == page_url:
            route.fulfill(content_type='text/html', body='<main>synthetic</main>')
            return
        payload = api.get(request.url)
        if payload is None:
            route.abort()
            return
        delay, status, body = payload
        if delay:
            time.sleep(delay)
        route.fulfill(status=status, content_type='application/json',
                      body=json.dumps(body, separators=(',', ':')))
    context.route('**/*', route_all)


def _batch_request(paths):
    return {
        'origin': CORETAX_ORIGIN, 'tokenPrefix': CORETAX_SESSION_PREFIX,
        'method': 'POST', 'path': paths[0], 'body': {},
        'timeoutMs': 5000, 'maxChars': 100000, 'rawResponse': True,
        'requests': [{'path': path, 'method': 'POST', 'body': {'n': index}}
                     for index, path in enumerate(paths)],
    }


def test_batch_returns_per_item_results_in_request_order(context):
    _serve(context, _PAGE_URL, {
        f'{CORETAX_ORIGIN}/api/slow': (0.3, 200, {'n': 0}),
        f'{CORETAX_ORIGIN}/api/fast': (0.0, 200, {'n': 1}),
    })
    page = context.new_page()
    page.goto(_PAGE_URL)
    page.evaluate(_TOKEN_JS)
    replies = page.evaluate(CORETAX_BROWSER_REQUEST_BATCH, _batch_request(
        [f'{CORETAX_ORIGIN}/api/slow', f'{CORETAX_ORIGIN}/api/fast']))
    assert replies == [
        {'status': 200, 'raw': '{"n":0}'},
        {'status': 200, 'raw': '{"n":1}'},
    ]


def test_batch_item_failure_stays_isolated(context):
    _serve(context, _PAGE_URL, {
        f'{CORETAX_ORIGIN}/api/broken': (0.0, 500, {'error': 'synthetic'}),
        f'{CORETAX_ORIGIN}/api/fine': (0.0, 200, {'n': 1}),
    })
    page = context.new_page()
    page.goto(_PAGE_URL)
    page.evaluate(_TOKEN_JS)
    replies = page.evaluate(CORETAX_BROWSER_REQUEST_BATCH, _batch_request(
        [f'{CORETAX_ORIGIN}/api/broken', f'{CORETAX_ORIGIN}/api/fine']))
    assert replies == [
        {'status': 500, 'kind': 'retryable', 'retryAfterMs': None},
        {'status': 200, 'raw': '{"n":1}'},
    ]


def test_batch_keeps_per_item_origin_guard(context):
    _serve(context, _FOREIGN_URL, {})
    page = context.new_page()
    page.goto(_FOREIGN_URL)
    page.evaluate(_TOKEN_JS)
    replies = page.evaluate(CORETAX_BROWSER_REQUEST_BATCH, _batch_request(
        [f'{CORETAX_ORIGIN}/api/one', f'{CORETAX_ORIGIN}/api/two']))
    assert replies == [{'error': 'origin'}, {'error': 'origin'}]


@pytest.mark.parametrize('body, expected_body, expected_code', [
    ({}, '{}', 'TwIAAA=='),
    ({'Name': 'Pajak Penghasilan Pasal 4 Ayat (2) Final é'},
     '{"Name":"Pajak Penghasilan Pasal 4 Ayat (2) Final é"}', '8DYAAA=='),
])
def test_single_request_signs_reviewed_body_vectors(context, body, expected_body, expected_code):
    captured = []

    def route_all(route):
        request = route.request
        if request.url == _PAGE_URL:
            route.fulfill(content_type='text/html', body='<main>synthetic</main>')
            return
        captured.append((request.method, request.post_data, request.headers.get('x-dgt-code')))
        route.fulfill(status=200, content_type='application/json', body='{"ok":true}')

    context.route('**/*', route_all)
    page = context.new_page()
    page.goto(_PAGE_URL)
    page.evaluate(_TOKEN_JS)
    reply = page.evaluate(CORETAX_BROWSER_REQUEST, {
        'origin': CORETAX_ORIGIN, 'tokenPrefix': CORETAX_SESSION_PREFIX,
        'method': 'POST', 'path': '/api/synthetic', 'body': body,
        'timeoutMs': 5000, 'maxChars': 100000, 'rawResponse': True,
    })
    assert reply == {'status': 200, 'raw': '{"ok":true}'}
    assert captured == [('POST', expected_body, expected_code)]


def test_batch_transport_wraps_the_reviewed_single_request():
    assert CORETAX_BROWSER_REQUEST_BATCH.startswith('async (request) => {')
    assert 'Promise.all(request.requests.map(single))' in CORETAX_BROWSER_REQUEST_BATCH
    assert CORETAX_BROWSER_REQUEST in CORETAX_BROWSER_REQUEST_BATCH
    assert CORETAX_BROWSER_REQUEST.count('async (request) =>') == 1
