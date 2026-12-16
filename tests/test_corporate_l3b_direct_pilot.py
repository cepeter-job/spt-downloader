"""L3-B direct reads compared with a fully captured DOM table."""
import json

import pytest

from support_isolated_browser import browser as browser
from test_corporate_l3_native import FOOTER, GRID, REFERENCES, catalog, request
from test_corporate_l3_projection import HEADERS, SPANS, inputs


def reply(payload):
    return {'status': 200, 'raw': json.dumps({'IsSuccessful': True, 'Payload': payload})}


@pytest.mark.parametrize(('defect', 'reason'), [
    (None, 'exact_match'),
    ('row', 'rows_mismatch'),
    ('footer', 'totals_mismatch'),
    ('total', 'count_mismatch'),
    ('http', 'request_failed'),
])
def test_direct_grid_compares_order_count_and_authoritative_totals(defect, reason):
    from coretax_l3b_pilot import compare_l3b
    from test_corporate_l3_projection import LABELS, project

    projected = project(*inputs())
    view = {**projected['tables'][1], 'pages': 2}
    requests = [request(0), request(10)]
    original_pages = inputs()[1]
    original_footer = inputs()[2]
    calls = []

    def fetch(endpoint, query):
        calls.append((endpoint, query))
        if endpoint == FOOTER:
            return reply({**original_footer, 'IncomeTax': 7} if defect == 'footer' else original_footer)
        rows = original_pages[query['First'] // 10]['data']
        if defect == 'http':
            return {'status': 403}
        if defect == 'row' and query['First'] == 0:
            rows = [{**rows[0], 'Name': 'Changed fixture'}, *rows[1:]]
        total = original_pages[0]['total']
        return reply({'Data': rows, 'TotalRecords': total + 1 if defect == 'total' else total})

    result = compare_l3b(view, 10, requests, True, LABELS['TAX_TYPE_BY_OTHER_PARTIES'], fetch)
    assert result['reason'] == reason
    assert result['result'] == ('matched' if defect is None else 'dom_fallback')
    assert view == {**projected['tables'][1], 'pages': 2}
    assert calls[0] == (GRID, requests[0])
    if defect in (None, 'footer'):
        assert calls[-1] == (FOOTER, {'ReturnSheetRecordId': requests[0]['ReturnSheetRecordId']})


def test_direct_grid_refuses_incomplete_dom_or_unobserved_page():
    from coretax_l3b_pilot import compare_l3b

    def unexpected(*args):
        pytest.fail('unverified DOM or request should never dispatch')
    assert compare_l3b({'complete': False}, 10, [], False, None, unexpected)['reason'] == 'dom_unverified'
    view = {'complete': True, 'headers': HEADERS[1], 'source_total': 11, 'body_row_count': 11,
            'pages': 2, 'footer_spans': SPANS[1], 'footer': [
                ['JUMLAH','0','0',''], ['KREDIT PAJAK LUAR NEGERI','','0',''], ['JUMLAH KREDIT PAJAK','','0','']]}
    assert compare_l3b(view, 10, [request(0)], True, {}, unexpected)['reason'] == 'request_unverified'

def test_direct_grid_dispatches_only_observed_reads_from_bound_dom(browser):
    from coretax_l3b_pilot import L3BDirectPilot
    from coretax_json import ORIGIN
    from test_corporate_l3_projection import project

    return_id = 'fixture-l3b-return'
    route_url = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/taxpayer/' + return_id + '/ICT_RCIT/aggregate?view=true'
    record = {'record_id': return_id, 'source_status': 'SPT Dilaporkan',
              'list_url': ORIGIN + '/returnsheets/id-ID/submitted-returnsheets/taxpayer',
              'source_fields': {'TaxTypeCode': 'ICT_RCIT', 'AggregateIdentifier': 'aggregate',
                                'TaxPeriodCode': '01122025'}}
    reference = REFERENCES['TAX_TYPE_BY_OTHER_PARTIES']
    footer_query = {'ReturnSheetRecordId': return_id}
    html = ('<rshshr-citr-l3-form><rshshr-citr-l3-grid2><p-table>'
            '<div class="p-paginator-rpp-options"><span class="p-dropdown-label">10</span></div>'
            '<table><tbody></tbody></table></p-table></rshshr-citr-l3-grid2></rshshr-citr-l3-form>'
            '<script>sessionStorage.setItem("cats-angular-clientuser:fixture",'
            'JSON.stringify({token_type:"Bearer",access_token:"synthetic-l3b-session"}));</script>')
    _, source_pages, footer = inputs()
    target = {**project(*inputs())['tables'][1], 'pages': 2}
    direct = []

    def respond(route):
        req = route.request
        if req.url == route_url:
            route.fulfill(body=html, content_type='text/html')
            return
        if req.url == reference and req.method == 'GET':
            payload = catalog('TAX_TYPE_BY_OTHER_PARTIES')
        elif req.url == FOOTER and req.method == 'POST':
            assert req.post_data_json == footer_query
            payload = footer
        elif req.url == GRID and req.method == 'POST':
            posted = req.post_data_json
            assert posted == request(posted['First'], return_id)
            source = source_pages[posted['First'] // 10]
            payload = {'Data': source['data'], 'TotalRecords': source['total']}
        else:
            route.abort()
            return
        if req.header_value('authorization') is not None:
            assert req.header_value('authorization') == 'Bearer synthetic-l3b-session'
            direct.append((req.url, req.post_data_json))
        route.fulfill(json={'IsSuccessful': True, 'Payload': payload})

    ctx = browser.new_context(locale='id-ID', timezone_id='Asia/Jakarta')
    try:
        ctx.route('**/*', respond)
        page = ctx.new_page()
        page.goto(route_url)
        with L3BDirectPilot(page, record, None) as pilot:
            page.evaluate("""async (loads) => {
                for (const {url, request} of loads) {
                    const r = await fetch(url, request ? {method:'POST', body: JSON.stringify(request)} : {});
                    await r.text();
                }
            }""", [{'url': reference, 'request': None}, {'url': GRID, 'request': request(0, return_id)},
                    {'url': GRID, 'request': request(10, return_id)}, {'url': FOOTER, 'request': footer_query}])
            result = pilot.compare(page.locator('table'), target)
        assert result == {'result': 'matched', 'reason': 'exact_match', 'pages_compared': 2}
        assert direct == [(GRID, request(0, return_id)), (GRID, request(10, return_id)), (FOOTER, footer_query)]
    finally:
        ctx.close()
