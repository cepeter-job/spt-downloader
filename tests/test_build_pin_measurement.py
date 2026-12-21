"""The build-pin re-measurement must read the assets the portal actually serves.

The reviewed MAIN chunk is above 4 MiB (see coretax_corporate._MEASURE_MAIN_PIN_JS
and tests/l7_observer_fixture.py), so a 4 MiB guard would refuse the one asset a
redeploy changes. These tests serve real over-4-MiB bodies from a local server
and measure them with the shipped scripts.
"""
import functools
import http.server
import threading

import pytest

from support_isolated_browser import browser as browser, isolated_context


SMALL = b'/* synthetic small chunk */'
# Above 4 MiB and below the 5 MiB reader bound, like the live MAIN bundle.
BIG = b'/* synthetic main chunk */' + b'x' * (4 * 1024 * 1024 + 512 * 1024)


@pytest.fixture
def origin(tmp_path):
    """A local origin serving one small and one over-4-MiB script."""
    serve = tmp_path / 'www'
    serve.mkdir()
    (serve / 'small.js').write_bytes(SMALL)
    (serve / 'main.js').write_bytes(BIG)
    # A retired chunk name serves the SPA shell: 2xx, but text/html.
    (serve / 'shell.html').write_bytes(b'<!doctype html><title>shell</title>')
    handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                                directory=str(serve))
    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield 'http://127.0.0.1:%d' % httpd.server_address[1]
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def test_small_asset_measures_with_the_default_reader(origin, browser):
    import coretax_corporate

    with isolated_context(browser) as context:
        page = context.new_page()
        page.goto(origin + '/small.js')
        digest = page.evaluate(coretax_corporate._MEASURE_PIN_JS, origin + '/small.js')
    assert isinstance(digest, str) and len(digest) == 64


def test_over_four_mib_asset_needs_the_main_reader(origin, browser):
    """The 4 MiB guard refuses the MAIN-sized body; the 5 MiB reader accepts it."""
    import coretax_corporate

    with isolated_context(browser) as context:
        page = context.new_page()
        page.goto(origin + '/small.js')
        refused = page.evaluate(coretax_corporate._MEASURE_PIN_JS, origin + '/main.js')
        measured = page.evaluate(coretax_corporate._MEASURE_MAIN_PIN_JS,
                                 origin + '/main.js')
    assert refused == 'too_large', 'the default reader must keep its 4 MiB bound'
    assert isinstance(measured, str) and len(measured) == 64


def test_retired_chunk_name_is_named_fallback_html(origin, browser):
    """A 2xx non-JS body is the retired-chunk shell, and must say so.

    This is the live 27 Nov case: the portal rolled new chunk names, so the
    pinned URL serves the SPA shell instead of a script.
    """
    import coretax_corporate

    with isolated_context(browser) as context:
        page = context.new_page()
        page.goto(origin + '/small.js')
        state = page.evaluate(coretax_corporate._MEASURE_PIN_JS, origin + '/shell.html')
    assert state == 'fallback_html'


def test_absent_asset_is_named_missing(origin, browser):
    """A non-2xx asset is 'missing', distinct from the retired-chunk shell."""
    import coretax_corporate

    with isolated_context(browser) as context:
        page = context.new_page()
        page.goto(origin + '/small.js')
        state = page.evaluate(coretax_corporate._MEASURE_PIN_JS, origin + '/absent.js')
    assert state == 'missing'

@pytest.mark.parametrize('chunk', ['803', '353'])
@pytest.mark.parametrize('mode', ['runtime', 'loaded', 'ambiguous', 'absent', 'cross_alias'])
def test_l1_discovery_uses_real_script_evidence(origin, browser, mode, chunk):
    """Run the shipped discovery JavaScript, not a mocked evaluate result."""
    import coretax_corporate

    old = origin + '/803.1111111111111111.js'
    new = origin + f'/{chunk}.2222222222222222.js'
    other_chunk = '353' if chunk == '803' else '803'
    runtime = origin + '/runtime.3333333333333333.js'
    with isolated_context(browser) as context:
        page = context.new_page()

        def route(request):
            url = request.request.url
            if url == origin + '/':
                tags = f'<script src="{runtime}"></script>'
                if mode in ('loaded', 'cross_alias'):
                    tags += f'<script src="{new}"></script>'
                request.fulfill(content_type='text/html', body='<html>' + tags + '</html>')
            elif url == runtime:
                mapping = "{'%s': '2222222222222222'}" % chunk if mode == 'runtime' else '{}'
                if mode == 'ambiguous':
                    mapping = "{'%s':'2222222222222222',%s:'4444444444444444'}" % (chunk, chunk)
                elif mode == 'cross_alias':
                    mapping = "{'%s':'4444444444444444'}" % other_chunk
                request.fulfill(content_type='application/javascript', body='void (' + mapping + ');')
            elif url == new:
                request.fulfill(content_type='application/javascript', body='/* synthetic L1 */')
            else:
                request.fulfill(content_type='text/html', body='<!doctype html>')
        page.route(origin + '/**', route)
        page.goto(origin + '/')
        discovered = page.evaluate(coretax_corporate._DISCOVER_PIN_JS, [old])
    assert discovered == ({old: new} if mode in ('runtime', 'loaded') else {})


def test_fetch_only_measurement_does_not_mint_loaded_script_proof(origin, browser):
    import coretax_corporate

    with isolated_context(browser) as context:
        page = context.new_page()
        page.goto(origin + '/shell.html')
        url = origin + '/small.js'
        assert len(page.evaluate(coretax_corporate._MEASURE_PIN_JS, url)) == 64
        assert len(page.evaluate(coretax_corporate._STRUCTURAL_BUILD_HASH, url)) == 64
        assert page.evaluate(coretax_corporate._BUILD_HASH, url) is None
        page.evaluate("url => new Promise((resolve, reject) => { const s = document.createElement('script'); s.onload = resolve; s.onerror = reject; s.src = url; document.head.append(s); })", url)
        assert len(page.evaluate(coretax_corporate._BUILD_HASH, url)) == 64

def test_discovery_does_not_fetch_unrelated_detail_route_parent(origin, browser):
    import coretax_corporate

    old = origin + '/803.1111111111111111.js'
    detail = origin + '/detail/record/view'
    requests = []
    with isolated_context(browser) as context:
        page = context.new_page()

        def route(request):
            requests.append(request.request.url)
            request.fulfill(content_type='text/html', body='<!doctype html><title>detail</title>')

        page.route(origin + '/**', route)
        page.goto(detail)
        before = list(requests)
        assert page.evaluate(coretax_corporate._DISCOVER_PIN_JS, [old]) == {}
        assert requests == before
