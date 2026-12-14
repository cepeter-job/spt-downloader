"""Synthetic Appportal requests from the authenticated document."""
import pytest

from support_isolated_browser import browser as browser, context as context
from spt_desktop.faktur import FakturIncomplete, FakturRefused, _search
from test_faktur_browser import HEAD, HOME, NPWP, PORTAL, SITE


SEARCH = SITE + '/portal/objekfakturct/hasil_oracle.php'
EMPTY_RESULT = (
    '<div class="panel-heading">Hasil Pencarian : Tahun Pajak 2025 Masa Pajak 01</div>'
    f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>'
    f'<tr><td>{NPWP}</td>{"<td>synthetic</td>" * 5}<td>tidak ada data</td></tr></tbody></table>'
)


def test_direct_search_uses_its_owned_session_and_the_exact_read_only_request(context):
    requests = []
    portal = PORTAL.replace("body.append('kasus', '');", "body.append('unknown', 'synthetic');")
    context.add_cookies([{'name': 'fixture_session', 'value': 'fixture', 'url': HOME}])

    def route_appportal(route):
        request = route.request
        if request.url == HOME:
            route.fulfill(content_type='text/html', body=portal)
        elif request.url == SEARCH:
            requests.append((request.method, request.post_data, request.all_headers()))
            route.fulfill(content_type='text/html', body=EMPTY_RESULT +
                          '<img src="/unexpected"><script>window.executed = true</script>')
        elif request.url == SITE + '/unexpected':
            requests.append(request.url)
            route.abort()
        else:
            route.abort()

    context.route('**/*', route_appportal)
    page = context.new_page()
    page.goto(HOME)
    assert _search(page, NPWP, 2025, '01', '2', lambda: None) == ('synthetic', None)
    assert len(requests) == 1
    method, body, headers = requests[0]
    assert method == 'POST'
    assert body == f'thpj=2025&masa=01&faktur=2&pkpm=1&npwp={NPWP}&kasus=&status=2'
    assert headers['cookie'] == 'fixture_session=fixture'
    assert headers['x-requested-with'] == 'XMLHttpRequest'
    assert headers['content-type'] == 'application/x-www-form-urlencoded; charset=UTF-8'
    assert page.locator('#txtNPWP').input_value() == ''
    assert page.locator('#output').inner_html() == ''
    assert page.evaluate('window.executed') is None


@pytest.mark.parametrize(('response', 'error', 'message'), [
    ({'status': 302, 'headers': {'location': SITE + '/login/'}}, FakturRefused, 'binding changed'),
    ({'status': 401, 'content_type': 'text/html', 'body': EMPTY_RESULT}, FakturIncomplete, 'HTML results'),
    ({'status': 200, 'content_type': 'application/json', 'body': EMPTY_RESULT},
     FakturIncomplete, 'HTML results'),
])
def test_search_refuses_redirect_and_unreviewed_response(context, response, error, message):
    redirected = []
    context.route(HOME, lambda route: route.fulfill(content_type='text/html', body=PORTAL))
    context.route(SEARCH, lambda route: route.fulfill(**response))

    def unexpected_login(route):
        redirected.append(route.request.method)
        route.abort()

    context.route(SITE + '/login/', unexpected_login)
    page = context.new_page()
    page.goto(HOME)
    with pytest.raises(error, match=message):
        _search(page, NPWP, 2025, '01', '1', lambda: None)
    assert redirected == []
