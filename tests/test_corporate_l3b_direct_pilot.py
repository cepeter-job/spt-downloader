"""L3-B direct reads compared with a fully captured DOM table."""
import json
from types import SimpleNamespace

import pytest

from support_isolated_browser import browser as browser
from test_corporate_l3_native import FOOTER, GRID, REFERENCES, catalog, request
from test_corporate_l3_projection import HEADERS, LABELS, SPANS, inputs, project


def reply(payload):
    return {'status': 200, 'raw': json.dumps({'IsSuccessful': True, 'Payload': payload})}


@pytest.mark.parametrize('footer_label', ['JUMLAH', 'TOTAL'])
@pytest.mark.parametrize(('defect', 'reason'), [
    (None, 'exact_match'),
    ('row', 'rows_mismatch'),
    ('footer', 'totals_mismatch'),
    ('total', 'count_mismatch'),
    ('http', 'request_failed'),
])
def test_direct_grid_compares_order_count_and_authoritative_totals(defect, reason, footer_label):
    import coretax_l3b_pilot as pilot_module

    projected = project(*inputs())
    projected['tables'][1]['footer'][0][0] = footer_label
    projected['tables'][1]['rows'][-3][0] = footer_label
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

    result = pilot_module.compare_l3b(view, 10, requests, True, LABELS['TAX_TYPE_BY_OTHER_PARTIES'], fetch)
    assert result['reason'] == reason
    assert result['result'] == ('matched' if defect is None else 'dom_fallback')
    assert view == {**projected['tables'][1], 'pages': 2}
    assert calls[0] == (GRID, requests[0])
    if defect in (None, 'footer'):
        assert calls[-1] == (FOOTER, {'ReturnSheetRecordId': requests[0]['ReturnSheetRecordId']})


def test_direct_grid_refuses_incomplete_dom_or_unobserved_page():
    import coretax_l3b_pilot as pilot_module

    def unexpected(*args):
        pytest.fail('unverified DOM or request should never dispatch')
    assert pilot_module.compare_l3b({'complete': False}, 10, [], False, None, unexpected)['reason'] == 'dom_unverified'
    view = {'complete': True, 'headers': HEADERS[1], 'source_total': 11, 'body_row_count': 11,
            'pages': 2, 'footer_spans': SPANS[1], 'footer': [
                ['JUMLAH','0','0',''], ['KREDIT PAJAK LUAR NEGERI','','0',''], ['JUMLAH KREDIT PAJAK','','0','']]}
    assert pilot_module.compare_l3b(view, 10, [request(0)], True, {}, unexpected)['reason'] == 'request_unverified'

@pytest.mark.parametrize('mode', ['normal', 'versioned', 'cutoff', 'changed-url', 'wrong-owner'])
def test_direct_grid_dispatches_only_observed_reads_from_bound_dom(browser, monkeypatch, mode, tmp_path):
    import coretax_l3b_pilot as pilot_module
    from coretax_json import ORIGIN
    from spt_desktop import diagnostics
    from test_diagnostics import records

    return_id = 'fixture-l3b-return'
    route_url = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/taxpayer/' + return_id + '/ICT_RCIT/aggregate?view=true'
    record = {'record_id': return_id, 'source_status': 'SPT Dilaporkan',
              'list_url': ORIGIN + '/returnsheets/id-ID/submitted-returnsheets/taxpayer',
              'source_fields': {'TaxTypeCode': 'ICT_RCIT', 'AggregateIdentifier': 'aggregate',
                                'TaxpayerAggregateIdentifier': 'taxpayer',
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
    ticks = [0.0]
    monkeypatch.setattr(pilot_module, 'time', SimpleNamespace(monotonic=lambda: ticks[0]))

    def respond(route):
        req = route.request
        if req.url == route_url:
            route.fulfill(body=html, content_type='text/html')
            return
        if req.url == reference and req.method == 'GET':
            payload = catalog('TAX_TYPE_BY_OTHER_PARTIES')
            if mode in ('versioned', 'cutoff'):
                payload[0]['Details'] = [
                    version for row in payload[0]['Details'] for version in (
                        {**row, 'CodeDescription': 'A OLD ' + row['CodeDescription'], 'ValidTo': '2026-01-01'},
                        {**row, 'ValidTo': '2030-01-01'})]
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
            ticks[0] += 45  # Simulate server-bound latency, without real sleeps.
        route.fulfill(json={'IsSuccessful': True, 'Payload': payload})

    ctx = browser.new_context(locale='id-ID', timezone_id='Asia/Jakarta')
    try:
        ctx.route('**/*', respond)
        page = ctx.new_page()
        page.goto(route_url)
        page.evaluate("() => {Date.now = () => Date.parse('2026-12-16T00:00:00Z')}")
        if mode == 'cutoff':
            page.evaluate("() => {Date.now = () => Date.parse('2025-12-31T23:59:59Z')}")
        with pilot_module.L3BDirectPilot(page, record, None) as pilot:
            page.evaluate("""async (loads) => {
                for (const {url, request} of loads) {
                    const r = await fetch(url, request ? {method:'POST', body: JSON.stringify(request)} : {});
                    await r.text();
                }
            }""", [{'url': reference, 'request': None}, {'url': GRID, 'request': request(0, return_id)},
                    {'url': GRID, 'request': request(10, return_id)}, {'url': FOOTER, 'request': footer_query}])
            if mode == 'cutoff':
                page.evaluate("() => {Date.now = () => Date.parse('2026-12-16T00:00:00Z')}")
            elif mode == 'changed-url':
                page.evaluate("() => history.replaceState(null, '', '?view=false')")
            elif mode == 'wrong-owner':
                page.evaluate("() => document.body.append(document.querySelector('table'))")
            with diagnostics.session(tmp_path, 'cli') as log:
                result = pilot.compare(page.locator('table'), target)
                assert log.flush()
        timing = [r for r in records(tmp_path) if r['event'].startswith('corporate.l3b_api_')]
        if mode in ('normal', 'versioned'):
            assert result == {'result': 'matched', 'reason': 'exact_match', 'pages_compared': 2}
            assert direct == [(GRID, request(0, return_id)), (GRID, request(10, return_id)), (FOOTER, footer_query)]
            assert ticks[0] == 135
            assert [(r['event'], r.get('pages'), r['duration_ms'], r['l3b_api_outcome']) for r in timing] == [
                ('corporate.l3b_api_page_timing', 1, 45000, 'returned'),
                ('corporate.l3b_api_page_timing', 2, 45000, 'returned'),
                ('corporate.l3b_api_footer_timing', None, 45000, 'returned')]
            assert 'synthetic-l3b-session' not in json.dumps(timing)
            assert return_id not in json.dumps(timing)
        else:
            assert result == {'result': 'dom_fallback',
                              'reason': 'catalog_unverified' if mode == 'cutoff' else 'owner_unverified',
                              'pages_compared': 0}
            assert direct == []
            assert timing == []
    finally:
        ctx.close()


@pytest.mark.parametrize('pages,expected', [(1, 125), (10, 665), (20, 1265), (21, None), (0, None), (True, None)])
def test_comparison_budget_includes_footer_and_refuses_unbounded_pages(pages, expected):
    import coretax_l3b_pilot as pilot_module

    assert pilot_module._comparison_budget(pages) == expected
    assert pilot_module._REQUEST_TIMEOUT_MS == 60_000


@pytest.mark.parametrize('defect', [
    'foreign-origin', 'wrong-status', 'wrong-type', 'wrong-taxpayer', 'missing-taxpayer',
    'invalid-return', 'invalid-aggregate', 'invalid-period', 'zero-year', 'query',
    'fragment', 'other-list', 'invalid-fields', 'trailing-slash', None,
])
def test_reviewed_url_requires_bound_submitted_identity(defect):
    import coretax_l3b_pilot as pilot_module
    from coretax_json import ORIGIN

    record = {'record_id': 'return-id', 'source_status': 'SPT Dilaporkan',
              'list_url': ORIGIN + '/returnsheets/id-ID/submitted-returnsheets/taxpayer',
              'source_fields': {'TaxTypeCode': 'ICT_RCIT', 'AggregateIdentifier': 'aggregate',
                                'TaxpayerAggregateIdentifier': 'taxpayer', 'TaxPeriodCode': '01122025'}}
    fields = record['source_fields']
    if defect == 'foreign-origin':
        record['list_url'] = record['list_url'].replace(ORIGIN, 'https://example.invalid')
    elif defect == 'wrong-status':
        record['source_status'] = 'other'
    elif defect == 'wrong-type':
        fields['TaxTypeCode'] = 'other'
    elif defect == 'wrong-taxpayer':
        fields['TaxpayerAggregateIdentifier'] = 'other'
    elif defect == 'missing-taxpayer':
        del fields['TaxpayerAggregateIdentifier']
    elif defect == 'invalid-return':
        record['record_id'] = 'a/b'
    elif defect == 'invalid-aggregate':
        fields['AggregateIdentifier'] = 'a/b'
    elif defect == 'invalid-period':
        fields['TaxPeriodCode'] = '012025'
    elif defect == 'zero-year':
        fields['TaxPeriodCode'] = '01120000'
    elif defect == 'query':
        record['list_url'] += '?x=1'
    elif defect == 'fragment':
        record['list_url'] += '#x'
    elif defect == 'other-list':
        record['list_url'] = record['list_url'].replace('submitted-returnsheets', 'draft-returnsheets')
    elif defect == 'invalid-fields':
        record['source_fields'] = []
    elif defect == 'trailing-slash':
        record['list_url'] += '/'
    expected = (ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/taxpayer/'
                'return-id/ICT_RCIT/aggregate?view=true', '2025')
    assert pilot_module._reviewed_url(record) == (expected if defect in (None, 'trailing-slash') else None)


@pytest.mark.parametrize('total,expected_pages', [(4654, 10), (10000, 20), (10001, 0)])
def test_large_l3b_comparison_admits_only_bounded_complete_pages(total, expected_pages):
    import coretax_l3b_pilot as pilot_module

    row = inputs()[1][0]['data'][0]
    labels = LABELS['TAX_TYPE_BY_OTHER_PARTIES']
    display = project(*inputs())['tables'][1]['rows'][0]
    pages = (total + 499) // 500
    # Reproduce the verified live 4654-row checkpoint's public shape and
    # exact TOTAL caption. All rows and amounts are synthetic.
    footer = [['TOTAL', '0', '0', ''], ['KREDIT PAJAK LUAR NEGERI', '', '0', ''],
              ['JUMLAH KREDIT PAJAK', '', '0', '']]
    view = {'complete': True, 'headers': HEADERS[1], 'source_total': total,
            'body_row_count': total, 'pages': pages, 'footer_spans': SPANS[1],
            'footer': footer, 'rows': [
                [str(i + 1), *display[1:]] for i in range(total)]}
    requests = [{**request(i), 'Rows': 500} for i in range(0, total, 500)]
    calls = []

    def fetch(endpoint, query):
        calls.append(endpoint)
        if endpoint == FOOTER:
            return reply({'TaxBase': 0, 'IncomeTax': 0, 'IncomeTaxUsd': 0})
        return reply({'Data': [row] * min(500, total - query['First']), 'TotalRecords': total})

    result = pilot_module.compare_l3b(view, 500, requests, True, labels, fetch)
    assert result['pages_compared'] == expected_pages
    assert result['reason'] == ('exact_match' if expected_pages else 'page_budget_or_shape')
    assert calls == ([GRID] * expected_pages + [FOOTER] if expected_pages else [])



@pytest.mark.parametrize('gate', ['page_size_invalid', 'footer_unobserved', 'offset_coverage'])
def test_request_refusal_logs_specific_gate_without_dispatch(gate, tmp_path):
    import coretax_l3b_pilot as pilot_module
    from spt_desktop import diagnostics
    from test_diagnostics import records

    view = {**project(*inputs())['tables'][1], 'pages': 2}
    size = 0 if gate == 'page_size_invalid' else 10
    requests = [request(0)] if gate == 'offset_coverage' else [request(0), request(10)]

    def unexpected(*args):
        pytest.fail('unverified evidence must not dispatch')

    with diagnostics.session(tmp_path, 'cli') as log:
        result = pilot_module.compare_l3b(
            view, size, requests, gate != 'footer_unobserved', {}, unexpected)
        assert log.flush()
    assert result['reason'] == 'request_unverified'
    event, = [r for r in records(tmp_path) if r['event'] == 'corporate.l3b_request_gate']
    assert event['l3b_request_gate'] == gate
    if gate == 'offset_coverage':
        assert (event['l3b_expected_pages'], event['l3b_observed_pages'],
                event['l3b_missing_pages'], event['l3b_extra_pages']) == (2, 1, 1, 0)
    assert requests[0]['ReturnSheetRecordId'] not in json.dumps(event)


@pytest.mark.parametrize('popup,mode', [
    (False, 'passive'), (True, 'passive'), (False, 'cached'), (True, 'cached'),
    (False, 'bad_kind'), (False, 'bad_locale'), (False, 'http'), (False, 'redirect'),
    (False, 'oversized'), (False, 'bad_version'), (False, 'bad_offsets'), (False, 'timeout'),
])
def test_pre_view_observer_retains_initial_footer_and_grid(browser, popup, mode, tmp_path, monkeypatch):
    import coretax_l3b_pilot as pilot_module
    from coretax_json import ORIGIN
    from spt_desktop import diagnostics
    from test_diagnostics import records

    record_id = 'early-footer-fixture'
    listing = ORIGIN + '/returnsheets/id-ID/submitted-returnsheets/taxpayer'
    detail_url = (ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/taxpayer/'
                  + record_id + '/ICT_RCIT/aggregate?view=true')
    record = {'record_id': record_id, 'source_status': 'SPT Dilaporkan', 'list_url': listing,
              'source_fields': {'TaxTypeCode': 'ICT_RCIT', 'AggregateIdentifier': 'aggregate',
                                'TaxpayerAggregateIdentifier': 'taxpayer', 'TaxPeriodCode': '01122025'}}
    reference = REFERENCES['TAX_TYPE_BY_OTHER_PARTIES']
    _, pages, footer = inputs()
    reads = [{'url': reference, 'body': None},
             {'url': FOOTER, 'body': {'ReturnSheetRecordId': record_id}},
             {'url': GRID, 'body': request(0, record_id)},
             {'url': GRID, 'body': request(10, record_id)}]
    if mode != 'passive':
        reads = reads[1:]
    if mode == 'bad_offsets':
        reads = reads[:-1]
    html = ('<rshshr-citr-l3-form><rshshr-citr-l3-grid2><p-table>'
            '<div class="p-paginator-rpp-options"><span class="p-dropdown-label">10</span></div>'
            '<table><tbody></tbody></table></p-table></rshshr-citr-l3-grid2></rshshr-citr-l3-form>'
            '<script>sessionStorage.setItem("cats-angular-clientuser:fixture",'
            'JSON.stringify({token_type:"Bearer",access_token:"synthetic-l3b-session"}));'
            '(async()=>{for(const r of ' + json.dumps(reads) + '){'
            'await (await fetch(r.url,r.body?{method:"POST",body:JSON.stringify(r.body)}:{})).text();'
            '}window.done=true;})();</script>')
    dispatched = []
    catalog_reads = []

    def respond(route):
        req = route.request
        if req.url == listing:
            route.fulfill(body='<button id="ViewButton">View</button>', content_type='text/html')
            return
        if req.url == detail_url:
            route.fulfill(body=html, content_type='text/html')
            return
        if req.url == reference:
            catalog_reads.append(req.method)
            payload = catalog('TAX_TYPE_BY_OTHER_PARTIES')
            if len(catalog_reads) > 1:
                if mode == 'bad_kind':
                    payload[0]['ReferenceDataType'] = 'COUNTRY_CODE'
                elif mode == 'bad_locale':
                    payload[0]['language'] = 'en-US'
                elif mode == 'http':
                    route.fulfill(status=403, json={'IsSuccessful': False})
                    return
                elif mode == 'redirect':
                    route.fulfill(status=302, headers={'location': listing})
                    return
                elif mode == 'oversized':
                    route.fulfill(body='x' * (4 * 1024 * 1024 + 1), content_type='application/json')
                    return
                elif mode == 'bad_version':
                    payload[0]['Details'] = [
                        version for row in payload[0]['Details'] for version in (
                            {**row, 'ValidTo': '2026-01-01'},
                            {**row, 'CodeDescription': 'Other', 'ValidTo': '2030-01-01'})]
        elif req.url == FOOTER:
            payload = footer
        elif req.url == GRID:
            source = pages[req.post_data_json['First'] // 10]
            payload = {'Data': source['data'], 'TotalRecords': source['total']}
        else:
            route.abort()
            return
        if req.header_value('authorization'):
            dispatched.append(req.url)
        route.fulfill(json={'IsSuccessful': True, 'Payload': payload})

    ctx = browser.new_context(locale='id-ID', timezone_id='Asia/Jakarta')
    try:
        ctx.route('**/*', respond)
        source = ctx.new_page()
        source.goto(listing)
        if mode != 'passive':
            # The application loaded the catalog before View. Simulate a
            # cached consumer: the detail itself will not request it again.
            source.evaluate('async url => {await (await fetch(url)).text()}', reference)
            source.wait_for_function('url => performance.getEntriesByName(url, "resource").length > 0',
                                     arg=reference)
        with pilot_module.L3BDirectPilot(source, record, None, before_view=True) as pilot:
            pilot.begin_readonly_view()
            if popup:
                with source.expect_popup() as opened:
                    source.evaluate('(url)=>window.open(url)', detail_url)
                detail = opened.value
            else:
                source.goto(detail_url)
                detail = source
            # Deliberately let all initial network reads finish before binding.
            detail.wait_for_function('window.done === true')
            pilot.bind_detail_page(detail)
            assert pilot.footer_observed is True
            assert pilot.observed_counts == {'grid': 1 if mode == 'bad_offsets' else 2,
                                             'footer': 1, 'catalog': int(mode == 'passive')}
            assert pilot.pre_view_catalog_resource is (mode != 'passive')
            target = {**project(*inputs())['tables'][1], 'pages': 2}
            if mode == 'bad_version':
                pilot.clock_start = None
            if mode == 'timeout':
                import coretax_corporate
                monkeypatch.setattr(coretax_corporate, '_REFERENCE_REACQUIRE_TIMEOUT_MS', 200)
                detail.evaluate('''url => {
                    const original = window.fetch;
                    window.fetch = (u, options) => {
                        if (u !== url || options?.cache !== 'reload') return original(u, options);
                        const body = new ReadableStream({start(controller) {
                            options.signal.addEventListener('abort', () => {
                                window.catalogAborted = true;
                                controller.error(new Error('synthetic abort'));
                            }, {once:true});
                        }});
                        return Promise.resolve({status:200, url, redirected:false, body,
                            headers:new Headers({'content-type':'application/json'})});
                    };
                }''', reference)
            with diagnostics.session(tmp_path, 'cli') as log:
                result = pilot.compare(detail.locator('table'), target)
                assert log.flush()
            events = [r for r in records(tmp_path) if r['event'] == 'corporate.l3b_catalog_acquisition']
            if mode in ('passive', 'cached'):
                assert result == {'result': 'matched', 'reason': 'exact_match', 'pages_compared': 2}
                assert dispatched == [GRID, GRID, FOOTER]
                event, = events
                assert event['l3b_catalog_outcome'] == 'verified'
                assert event['l3b_catalog_source'] == ('passive' if mode == 'passive' else 'reacquired')
            else:
                assert result == {'result': 'dom_fallback',
                                  'reason': 'request_unverified' if mode == 'bad_offsets' else 'catalog_unverified',
                                  'pages_compared': 0}
                assert dispatched == []
                if mode == 'bad_offsets':
                    assert events == []
                else:
                    event, = events
                    assert event['l3b_catalog_outcome'] == 'unverified'
                    assert event['l3b_catalog_source'] == 'reacquired'
            assert catalog_reads == ['GET'] * (1 if mode in ('passive', 'bad_offsets', 'timeout') else 2)
            if mode == 'timeout':
                assert detail.evaluate('window.catalogAborted === true')
            assert record_id not in json.dumps(events)
            assert 'synthetic-l3b-session' not in json.dumps(events)
    finally:
        ctx.close()



@pytest.mark.parametrize('gate', [
    'incomplete', 'headers', 'footer_spans', 'source_total', 'body_count',
    'footer_shape', 'footer_label',
])
def test_dom_refusal_reports_exact_gate_without_catalog_or_grid_dispatch(gate, tmp_path):
    import coretax_l3b_pilot as pilot_module
    from spt_desktop import diagnostics
    from test_diagnostics import records

    view = {**project(*inputs())['tables'][1], 'pages': 2}
    private = 'SYNTHETIC_PRIVATE_FOOTER'
    if gate == 'incomplete':
        view['complete'] = False
    elif gate == 'headers':
        view['headers'] = [private]
    elif gate == 'footer_spans':
        view['footer_spans'] = []
    elif gate == 'source_total':
        view['source_total'] = True
    elif gate == 'body_count':
        view['body_row_count'] -= 1
    elif gate == 'footer_shape':
        view['footer'][1].pop()
    else:
        view['footer'][0][0] = private

    def unexpected(*args):
        pytest.fail('DOM refusal must not authorize any catalog or grid dispatch')

    with diagnostics.session(tmp_path, 'cli') as log:
        result = pilot_module.compare_l3b(view, 10, [request(0), request(10)],
            True, None, unexpected, catalog_loader=unexpected)
        assert log.flush()
    assert result == {'result': 'dom_fallback', 'reason': 'dom_unverified', 'pages_compared': 0}
    event, = [row for row in records(tmp_path) if row['event'] == 'corporate.l3b_dom_gate']
    assert event['l3b_dom_gate'] == gate
    assert private not in json.dumps(event)

@pytest.mark.parametrize('category', ['same_date_permutation', 'page_permutation',
    'cross_page_membership', 'ordinal', 'tax_label', 'amount_format', 'amount_difference',
    'date_difference', 'row_content', 'shape'])
def test_mismatch_diagnostic_categories_are_private(category, tmp_path):
    import coretax_l3b_pilot as pilot_module
    from spt_desktop import diagnostics
    from test_diagnostics import records

    a = ['501', 'PRIVATE-A', 'TIN-A', 'label', '1.000', '20', 'SLIP-A', 'date-A']
    b = ['502', 'PRIVATE-B', 'TIN-B', 'label', '2.000', '30', 'SLIP-B', 'date-A']
    c = ['500', 'PRIVATE-C', 'TIN-C', 'label', '3.000', '40', 'SLIP-C', 'date-A']
    if category == 'page_permutation':
        b[7] = 'date-B'
    expected = [a, b]
    actual = [a.copy(), b.copy()]
    if category in ('same_date_permutation', 'page_permutation'):
        actual = [['501', *b[1:]], ['502', *a[1:]]]
    elif category == 'cross_page_membership':
        actual[0] = ['501', *c[1:]]
    elif category == 'shape':
        actual[0].pop()
    else:
        index, value = {'ordinal': (0, '999'), 'tax_label': (3, 'other'),
            'amount_format': (4, '1000'), 'amount_difference': (4, '1001'),
            'date_difference': (7, 'other-date'), 'row_content': (1, 'PRIVATE-D')}[category]
        actual[0][index] = value
    with diagnostics.session(tmp_path, 'cli') as log:
        pilot_module._row_mismatch(actual, expected, [c, *expected], 500, 500)
        assert log.flush()
    event, = [r for r in records(tmp_path) if r['event'] == 'corporate.l3b_rows_mismatch']
    assert event['l3b_mismatch_category'] == category
    assert event['pages'] == 2 and event['l3b_mismatch_row'] == 501
    assert event['l3b_mismatch_column'] == (0 if category == 'shape' else
        next(i+1 for i, (x,y) in enumerate(zip(actual[0], expected[0])) if x != y))
    assert 'PRIVATE' not in json.dumps(event) and 'TIN-' not in json.dumps(event)

@pytest.mark.parametrize(('variant', 'reason'), [
    ('literal', 'exact_match'), ('bare', 'rows_mismatch'),
    ('different_code', 'rows_mismatch'), ('unknown_code', 'unverified_response'),
    ('changed_catalog', 'rows_mismatch'), ('missing_catalog', 'unverified_response'),
    ('wrong_dom_label', 'rows_mismatch'), ('amount', 'rows_mismatch'),
    ('footer', 'totals_mismatch'),
])
def test_l3b_literal_article23_renderer_branch_at_second_page(variant, reason, tmp_path):
    import coretax_l3b_pilot as pilot_module
    from spt_desktop import diagnostics
    from test_diagnostics import records

    # Saved live checkpoint: absolute row 502 has literal ARTICLE23;
    # page 2 contains both caption and literal. All source values here
    # are synthetic, and the historical raw response was not retained.
    _, pages, footer = inputs()
    row = pages[0]['data'][0]
    total = 502
    source_rows = [{**row, 'TaxType': 'ARTICLE23'} for _ in range(total)]
    labels = dict(LABELS['TAX_TYPE_BY_OTHER_PARTIES'])
    display = [pilot_module.project_l3_domestic_row(r, i, labels)[0]
               for i, r in enumerate(pilot_module._payload(reply(source_rows)['raw']), 1)]
    display[501][3] = 'ARTICLE23'
    view = {'complete': True, 'headers': HEADERS[1], 'source_total': total,
            'body_row_count': total, 'pages': 2, 'footer_spans': SPANS[1],
            'footer': [['TOTAL', '50', '40', ''], ['KREDIT PAJAK LUAR NEGERI', '', '0', ''],
                       ['JUMLAH KREDIT PAJAK', '', '40', '']],
            'rows': display}
    if variant == 'bare':
        source_rows[501]['TaxType'] = 'Pasal 23'
    elif variant == 'different_code':
        source_rows[501]['TaxType'] = 'SYNTHETIC-TAX'
    elif variant == 'unknown_code':
        source_rows[501]['TaxType'] = 'UNREVIEWED'
    elif variant == 'changed_catalog':
        labels['ARTICLE23'] = 'Different description'
        for r in display[:-1]:
            r[3] = 'Different description'
    elif variant == 'missing_catalog':
        del labels['ARTICLE23']
    elif variant == 'wrong_dom_label':
        display[501][3] = 'ARTICLE24'
    elif variant == 'amount':
        source_rows[501]['TaxBase'] += 1

    calls = []

    def fetch(endpoint, query):
        calls.append(endpoint)
        if endpoint == FOOTER:
            return reply({**footer, 'IncomeTax': 41} if variant == 'footer' else footer)
        first = query['First']
        return reply({'Data': source_rows[first:first + 500], 'TotalRecords': total})

    requests = [{**request(i), 'Rows': 500} for i in (0, 500)]
    before = json.dumps(view, sort_keys=True)
    with diagnostics.session(tmp_path, 'cli') as log:
        result = pilot_module.compare_l3b(view, 500, requests, True, labels, fetch)
        assert log.flush()
    assert result['reason'] == reason
    assert result['result'] == ('matched' if reason == 'exact_match' else 'dom_fallback')
    assert json.dumps(view, sort_keys=True) == before
    events = [r for r in records(tmp_path) if r['event'] == 'corporate.l3b_literal_tax_label']
    if variant in ('literal', 'amount', 'footer'):
        assert [(r['pages'], r['count']) for r in events] == [(2, 1)]
    else:
        assert events == []
    if variant in ('literal', 'footer'):
        assert calls == [GRID, GRID, FOOTER]
    else:
        assert FOOTER not in calls

@pytest.mark.parametrize(('variant', 'mask', 'position', 'name_kind', 'order'), [
    ('edge', 2, 'same_position', 'edge_whitespace', 'unresolved'),
    ('space', 2, 'same_position', 'whitespace', 'unresolved'),
    ('nfc', 2, 'same_position', 'unicode_canonical', 'unresolved'),
    ('nfkc', 2, 'same_position', 'unicode_compatibility', 'unresolved'),
    ('case', 2, 'same_position', 'case_only', 'unresolved'),
    ('name_amount', 18, 'same_position', 'different', 'unresolved'),
    ('swap', 86, 'same_page', 'different', 'same_date_permutation'),
    ('cross', 86, 'other_page', 'different', 'cross_page_membership'),
    ('duplicate', 2, 'ambiguous', 'different', 'unresolved'),
    ('absent', 66, 'absent', 'different', 'unresolved'),
])
def test_page7_evidence_is_private_and_does_not_relax_equality(
        variant, mask, position, name_kind, order, tmp_path):
    import coretax_l3b_pilot as pilot_module
    from spt_desktop import diagnostics
    from test_diagnostics import records

    # Historical DOM has a unique identity at row 3055, surrounded by
    # same-date records. These are synthetic hypotheses, not recovered API rows.
    a = ['3055', 'PRIVATE A', 'TIN-A', 'ARTICLE23', '10', '1', 'SLIP-A', 'date']
    b = ['3056', 'PRIVATE B', 'TIN-B', 'PPh Pasal 23', '20', '1', 'SLIP-B', 'date']
    c = ['2999', 'PRIVATE C', 'TIN-C', 'ARTICLE23', '30', '1', 'SLIP-C', 'date']
    expected = [a, b]
    actual = [a.copy(), b.copy()]
    body = [c.copy() for _ in range(3054)] + expected
    if variant == 'edge':
        actual[0][1] = ' PRIVATE A '
    elif variant == 'space':
        actual[0][1] = 'PRIVATE  A'
    elif variant == 'nfc':
        a[1] = 'PRIVATE \u00e9'
        actual[0][1] = 'PRIVATE e\u0301'
    elif variant == 'nfkc':
        actual[0][1] = 'PRIVATE \uff21'
    elif variant == 'case':
        actual[0][1] = 'private a'
    elif variant == 'name_amount':
        actual[0][1], actual[0][4] = 'PRIVATE D', '11'
    elif variant == 'swap':
        actual = [[a[0], *b[1:3], a[3], *b[4:]], [b[0], *a[1:3], b[3], *a[4:]]]
    elif variant == 'cross':
        body = [a.copy() for _ in range(3054)] + expected
        for i, row in enumerate(body[:3054]):
            row[2], row[6] = 'unrelated', str(i)
        body[2998] = c
        actual[0] = [a[0], *c[1:]]
    elif variant == 'duplicate':
        body[0] = a.copy()
        actual[0][1] = 'PRIVATE D'
    elif variant == 'absent':
        actual[0][1], actual[0][6] = 'PRIVATE D', 'SLIP-X'
    with diagnostics.session(tmp_path, 'cli') as log:
        prefix = body[3000:3054]
        pilot_module._row_mismatch(prefix + actual, prefix + expected, body, 3000, 500)
        assert log.flush()
    event, = [r for r in records(tmp_path) if r['event'] == 'corporate.l3b_mismatch_evidence']
    assert event['l3b_mismatch_row'] == 3055 and event['pages'] == 7
    assert event['l3b_difference_mask'] == mask
    assert event['l3b_identity_position'] == position
    assert event['l3b_name_difference'] == name_kind
    assert event['l3b_order_evidence'] == order
    if position == 'same_position':
        assert event['l3b_identity_row'] == 3055
        assert event['l3b_identity_difference_mask'] == mask
    elif position == 'same_page':
        assert event['l3b_identity_row'] == 3056
        assert event['l3b_identity_difference_mask'] == 9
    elif position == 'other_page':
        assert event['l3b_identity_row'] == 2999
        assert event['l3b_identity_difference_mask'] == 1
    else:
        assert 'l3b_identity_row' not in event
    assert actual != expected
    assert all(secret not in json.dumps(event) for secret in ('PRIVATE', 'TIN-', 'SLIP-'))


def test_mismatch_masks_reject_unbounded_or_noninteger_fields(tmp_path):
    from spt_desktop import diagnostics
    from test_diagnostics import records

    with diagnostics.session(tmp_path, 'cli') as log:
        diagnostics.record('corporate.l3b_mismatch_evidence', l3b_difference_mask=256,
                           l3b_identity_difference_mask=True, l3b_name_difference='PRIVATE')
        assert log.flush()
    event, = [r for r in records(tmp_path) if r['event'] == 'corporate.l3b_mismatch_evidence']
    assert 'l3b_difference_mask' not in event
    assert 'l3b_identity_difference_mask' not in event
    assert 'l3b_name_difference' not in event

@pytest.mark.parametrize('variant', ['exact', 'name_whitespace', 'same_date_swap',
                                     'different_name', 'noncanonical_dom', 'other_column'])
def test_live_page7_shape_preserves_exact_match_gate(variant, tmp_path):
    import coretax_l3b_pilot as pilot_module
    from spt_desktop import diagnostics
    from test_diagnostics import records

    # Reproduce the saved live table size, page boundary and first mismatch
    # position with entirely synthetic values. Live diagnostics prove a
    # name-only whitespace mismatch; the original API text was not retained.
    _, pages, footer = inputs()
    total = 4654
    source_rows = [{**pages[0]['data'][0], 'RecordId': f'fixture-{i}',
                    'Name': f'PRIVATE NAME {i}', 'TIN': f'fixture-tin-{i}',
                    'WithholdingSlipsNumber': f'fixture-slip-{i}', 'TaxType': 'ARTICLE23'}
                   for i in range(total)]
    labels = dict(LABELS['TAX_TYPE_BY_OTHER_PARTIES'])
    display = [pilot_module.project_l3_domestic_row(r, i, labels)[0]
               for i, r in enumerate(pilot_module._payload(reply(source_rows)['raw']), 1)]
    for row in display[500:]:
        row[3] = 'ARTICLE23'
    view = {'complete': True, 'headers': HEADERS[1], 'source_total': total,
            'body_row_count': total, 'pages': 10, 'footer_spans': SPANS[1],
            'footer': [['TOTAL', '50', '40', ''], ['KREDIT PAJAK LUAR NEGERI', '', '0', ''],
                       ['JUMLAH KREDIT PAJAK', '', '40', '']],
            'rows': display}
    if variant == 'name_whitespace':
        source_rows[3054]['Name'] = '  PRIVATE\t\u00a0NAME\n3054 '
    elif variant == 'different_name':
        source_rows[3054]['Name'] = ' PRIVATE OTHER 3054 '
    elif variant == 'noncanonical_dom':
        view['rows'][3054][1] = 'PRIVATE  NAME 3054'
    elif variant == 'other_column':
        source_rows[3054]['WithholdingSlipsNumber'] += ' '
    elif variant == 'same_date_swap':
        source_rows[3054], source_rows[3055] = source_rows[3055], source_rows[3054]
    calls = []

    def fetch(endpoint, query):
        calls.append(endpoint)
        if endpoint == FOOTER:
            return reply(footer)
        first = query['First']
        return reply({'Data': source_rows[first:first + 500], 'TotalRecords': total})

    requests = [{**request(i), 'Rows': 500} for i in range(0, total, 500)]
    before = json.dumps(view, sort_keys=True)
    with diagnostics.session(tmp_path, 'cli') as log:
        result = pilot_module.compare_l3b(view, 500, requests, True, labels, fetch)
        assert log.flush()
    assert json.dumps(view, sort_keys=True) == before
    events = [r for r in records(tmp_path) if r['event'] == 'corporate.l3b_mismatch_evidence']
    name_events = [r for r in records(tmp_path) if r['event'] == 'corporate.l3b_name_whitespace']
    if variant in ('exact', 'name_whitespace'):
        assert result == {'result': 'matched', 'reason': 'exact_match', 'pages_compared': 10}
        assert calls == [GRID] * 10 + [FOOTER]
        assert events == []
        if variant == 'name_whitespace':
            event, = name_events
            assert event['pages'] == 7 and event['count'] == 1
            assert 'PRIVATE' not in json.dumps(event)
        else:
            assert name_events == []
    else:
        assert result == {'result': 'dom_fallback', 'reason': 'rows_mismatch', 'pages_compared': 6}
        assert calls == [GRID] * 7
        event, = events
        assert event['l3b_mismatch_row'] == 3055 and event['pages'] == 7
        if variant in ('different_name', 'noncanonical_dom'):
            assert event['l3b_difference_mask'] == 2
            assert event['l3b_identity_position'] == 'same_position'
            assert event['l3b_identity_name_difference'] == (
                'different' if variant == 'different_name' else 'whitespace')
        elif variant == 'other_column':
            assert event['l3b_difference_mask'] == 64
            assert event['l3b_identity_position'] == 'absent'
        else:
            assert event['l3b_identity_row'] == 3056
            assert event['l3b_order_evidence'] == 'same_date_permutation'
        assert 'PRIVATE' not in json.dumps(event) and 'fixture-slip' not in json.dumps(event)


def test_name_projection_matches_real_table_js_and_not_python_whitespace(browser):
    import coretax_browser as driver
    import coretax_l3b_pilot as pilot_module

    # Include the ECMAScript/Python differences, controls and combining text.
    # Only synthetic cells are constructed; no portal traffic.
    names = [
        ('  PT   EXAMPLE  ', 'PT EXAMPLE'),
        ('PT\tEXAMPLE', 'PT EXAMPLE'),
        ('PT\r\nEXAMPLE', 'PT EXAMPLE'),
        ('PT\u00a0EXAMPLE', 'PT EXAMPLE'),
        ('\ufeffPT\u2028\u2029EXAMPLE\ufeff', 'PT EXAMPLE'),
        ('PT\u0085EXAMPLE', 'PT\u0085EXAMPLE'),
        ('PT\u001c\u001d\u001e\u001fEXAMPLE', 'PT\u001c\u001d\u001e\u001fEXAMPLE'),
        ('PT\u200bEXAMPLE', 'PT\u200bEXAMPLE'),
        ('PT e\u0301', 'PT e\u0301'),
        ('PT \uff21', 'PT \uff21'),
        ('pt EXAMPLE', 'pt EXAMPLE'),
        ('\t\u00a0\ufeff', ''),
        ('', ''),
        ('<PT> & EXAMPLE', '<PT> & EXAMPLE'),
    ]
    # Exhaustively test every code point for which either runtime's
    # whitespace rule could differ, including the full Unicode BMP.
    for code in (9, 10, 11, 12, 13, 28, 29, 30, 31, 32, 133, 160, 5760,
                 6158, *range(8192, 8204), 8232, 8233, 8239, 8287, 12288, 65279):
        char = chr(code)
        raw = char + 'A' + char + 'B' + char
        expected = 'A B' if code in (9, 10, 11, 12, 13, 32, 160, 5760,
                                    *range(8192, 8203), 8232, 8233, 8239, 8287,
                                    12288, 65279) else raw
        names.append((raw, expected))

    context = browser.new_context()
    try:
        page = context.new_page()
        page.set_content('<table><tbody></tbody></table>')
        page.evaluate("""names => {
          const body=document.querySelector('tbody');
          for(const name of names){
            const cell=body.insertRow().insertCell();
            cell.style.whiteSpace='pre';
            const title=document.createElement('span');
            title.className='p-column-title';
            title.textContent='not part of the name';
            cell.append(title);
            const span=document.createElement('span');
            span.textContent=name;
            cell.append(span);
          }
        }""", [raw for raw, _ in names])
        actual = page.locator('table').evaluate(driver.TABLE_JS)['rows']
        assert actual == [[expected] for _, expected in names]
        assert [pilot_module._project_dom_name(raw) for raw, _ in names] == [
            expected for _, expected in names]
        assert page.locator('td').first.evaluate('(cell)=>cell.innerText') != actual[0][0]
    finally:
        context.close()


def test_native_l3_name_remains_source_preserving():
    import coretax_l3b_pilot as pilot_module

    _, pages, _ = inputs()
    raw = {**pages[0]['data'][0], 'Name': ' PRIVATE\t\u00a0NAME '}
    source, = pilot_module._payload(reply([raw])['raw'])
    labels = LABELS['TAX_TYPE_BY_OTHER_PARTIES']
    result, _ = pilot_module.project_l3_domestic_row(source, 1, labels)
    assert result[1] == raw['Name']
