"""Synthetic tests of the isolated period-query experiment."""
import json
from copy import deepcopy

import pytest

import coretax_mpn_period_probe as period_probe
from coretax_mpn import MpnSafetyError, MpnUnsupported, _source_digest, decode_mpn
from coretax_mpn_browser import _accept_snapshot
from test_mpn import scope_run
from test_mpn_pagination import payload, source_rows
from test_mpn_capture_protocol import snapshot
from test_mpn_reference_acquisition import catalog_bytes
from support_isolated_browser import browser as browser


def catalog():
    body = json.loads(catalog_bytes())
    group = next(g for g in body['Payload'] if g['ReferenceDataType'] == 'PERIOD')
    template = group['Details'][0]
    for code in ['02022025', '01032025', '01122025', '01012024', 'ambiguous']:
        group['Details'].append({**template, 'Code': code, 'CodeDescription': 'Synthetic '+code})
    return json.dumps(body).encode()


def test_catalog_plan_uses_all_codes_and_reports_unclassified():
    plan = period_probe.period_plan(catalog(), 2025)
    assert plan['codes'] == ['01012025', '01032025', '01122025', '02022025']
    assert plan['unclassified_codes'] == 1
    assert period_probe.period_rule(plan['codes'])['MatchMode'] == 'any-equals-equals-equals-equals'
    assert period_probe.period_rule(['01012025'])['Value'] == '01012025'
    with pytest.raises(MpnUnsupported):
        period_probe.period_plan(catalog(), 2026)


@pytest.mark.parametrize('codes', [[], ['bad'], ['01012025','01012025'], [None], [{}]])
def test_period_rule_rejects_unproved_candidates(codes):
    with pytest.raises(MpnUnsupported):
        period_probe.period_rule(codes)


@pytest.mark.parametrize('size', [10,25,50])
def test_experimental_page_contract_distinguishes_empty_and_rounded(size):
    assert period_probe.page_contract(payload(0,0),0,size,None,None) == ('fixed-v1',0,'terminal')
    assert period_probe.page_contract(payload(0,size),0,size,None,None) == ('frontier-v1',size,'rounded')
    assert period_probe.page_contract(payload(size,size+1),0,size,None,None) == ('frontier-v1',size+1,'continue')
    assert period_probe.page_contract(payload(3,2*size),size,size,size+1,'frontier-v1') == ('frontier-v1',2*size,'rounded')
    with pytest.raises(MpnSafetyError):
        period_probe.page_contract(payload(3,2*size+2),size,size,size+1,'frontier-v1')


@pytest.mark.parametrize('scoped', [False,True])
@pytest.mark.parametrize('case', ['match','changed','extra','missing','stop_before_write'])
def test_experimental_scan_compares_complete_original_rows(tmp_path, scoped, case):
    run = scope_run()
    parents = source_rows(3)
    expected = {r['RecordId']: _source_digest(r) for r in parents}
    returned = deepcopy(parents)
    if case == 'changed':
        returned[0]['PeriodCode'] = '02022025'
    elif case == 'extra':
        returned.append(source_rows(4)[3])
    elif case == 'missing':
        returned.pop()
    class UI:
        taxpayer = parents[0]['TaxpayerAggregateIdentifier']
        reference_raw = catalog()
        def __init__(self):
            self.run = run
            self.list_snapshot = snapshot(parents)
            self.calls = []
        def open(self): pass
        def _freeze_catalog(self): pass
        def finish(self): pass
        def _direct_page(self, kind, query, previous, *, period_probe):
            assert kind == 'list' and period_probe and previous is self.list_snapshot
            self.calls.append(query)
            rows = returned if query['First'] == 0 else []
            total = 50 if query['First'] == 0 else 100
            packet = snapshot(rows,total=total,first=query['First'])
            packet['raw'] = packet['raw'].replace(b'"Payload":{',b'"Payload":{"Index":null,',1)
            packet.update(request=query, page_size=50, origin='period-probe-diagnostic-v1', diagnostic_only=True)
            return packet
    ui = UI()
    if case == 'stop_before_write':
        def check_cancel():
            if ui.calls:
                raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            period_probe.scan(ui, expected, period_probe.period_plan(catalog(), 2025), tmp_path,
                              scoped=scoped, max_pages=3, check_cancel=check_cancel)
        assert len(ui.calls) == 1
        assert not (tmp_path / '000001.json').exists()
        assert not (tmp_path / 'diagnostic-receipt.json').exists()
        return
    result = period_probe.scan(ui, expected, period_probe.period_plan(catalog(),2025),tmp_path,scoped=scoped,max_pages=3)
    assert result['match'] is (case == 'match')
    assert [q['First'] for q in ui.calls] == [0,50]
    assert all(q['Rows']==50 for q in ui.calls)
    assert all(any(f['PropertyName']=='PeriodCode' for f in q['Filters']) is scoped for q in ui.calls)
    assert result['complete_scan']
    receipt = json.loads((tmp_path/'diagnostic-receipt.json').read_text(encoding='utf-8'))
    assert len(receipt['pages']) == 2
    assert decode_mpn((tmp_path/'000001.json').read_bytes())['Payload']['TotalRecords'] == '50'
    with pytest.raises(MpnUnsupported):
        _accept_snapshot(ui.list_snapshot,'list',50)


def test_comparison_requires_ids_and_content_not_just_count():
    assert period_probe.compare({'a':'x','b':'y'},{'a':'z','c':'y'}) == {
        'expected_parents':2,'actual_parents':2,'missing':1,'extra':1,'changed':1,'match':False}

@pytest.mark.parametrize('scoped', [False, True])
def test_real_owned_browser_experimental_query_isolated(browser, tmp_path, monkeypatch, scoped):
    from coretax_mpn import DEBIT_NONZERO_INVENTORY
    import coretax_mpn_ui as mpn_ui
    from test_mpn_capture_browser import portal
    parents = source_rows(3)
    expected = {r['RecordId']: _source_digest(r) for r in parents}
    requests = []
    with portal(browser, monkeypatch, direct_case='success',
                catalog_response=json.loads(catalog())) as (page, metrics):
        def route(route):
            query = route.request.post_data_json
            if query['Rows'] != 50:
                route.fallback()
                return
            requests.append(query)
            assert route.request.all_headers().get('authorization') == 'Bearer SYNTHETIC_MPN_TOKEN'
            first = query['First']
            assert first in (0,50)
            raw = snapshot(parents if first == 0 else [], first=first, total=first+50)['raw']
            raw = raw.replace(b'"Payload":{',b'"Payload":{"Index":null,',1)
            route.fulfill(body=raw,content_type='application/json')
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run = scope_run()
        run['mpn'] = {'inventory_scope': DEBIT_NONZERO_INVENTORY}
        with mpn_ui.AccountingUI(page,run,tmp_path) as ui:
            result = period_probe.scan(ui,expected,period_probe.period_plan(catalog(),2025),tmp_path,scoped=scoped,max_pages=3)
            assert result['match']
            assert ui.list_snapshot['diagnostic_only']
            with pytest.raises(MpnUnsupported):
                _accept_snapshot(ui.list_snapshot,'list',50)
        assert [q['First'] for q in requests] == [0,50]
        assert not metrics['detail']
        assert all(any(f['PropertyName']=='PeriodCode' for f in q['Filters']) is scoped for q in requests)


@pytest.mark.parametrize('size', [10,25,50])
@pytest.mark.parametrize('count', [0,3])
def test_owned_first_rounded_search_returns_candidate_not_complete(tmp_path, monkeypatch, size, count):
    from coretax_mpn import DEBIT_NONZERO_INVENTORY
    from test_mpn_source_custody import source_ui
    from test_mpn_browser import Request, Response
    ui, _, _ = source_ui(tmp_path,monkeypatch)
    observer = ui.observer
    observer.preparation_scope = DEBIT_NONZERO_INVENTORY
    observer.preparation_npwp = scope_run()['npwp']
    try:
        token = observer.begin_action('list')
        packet = snapshot(source_rows(count),total=size)
        query = packet['request']
        query['Rows'] = size
        request = Request(ui.page)
        request.post_data = json.dumps(query)
        observer.on_request(request)
        response = Response(request)
        response._body = packet['raw'].replace(b'"Payload":{',b'"Payload":{"Index":null,',1)
        observer.on_response(response)
        result = observer.wait(0,'list',action=token)
        assert result['terminal_role']=='rounded-tail-v1'
        assert result['total']==size and len(result['rows'])==count
        assert not observer.failed
        observer.end_action(token)
    finally:
        observer.close()

@pytest.mark.parametrize('scoped', [False, True])
@pytest.mark.parametrize('offset', [0, 10, 25, 50, 900])
def test_warm_search_anchor_resets_from_held_baseline(browser, tmp_path, monkeypatch, scoped, offset):
    from coretax_mpn import DEBIT_NONZERO_INVENTORY
    import coretax_mpn_ui as mpn_ui
    from test_mpn_capture_browser import portal
    import hashlib
    parents = source_rows(3)
    expected = {r['RecordId']: _source_digest(r) for r in parents}
    queries = []
    size = 25 if offset == 25 else 10
    stale_raw = snapshot([], first=offset, total=offset+size)['raw'].replace(
        b'"Payload":{', b'"Payload":{"Index":null,', 1)
    with portal(browser, monkeypatch, direct_case='success',
                warm_search_first=offset, warm_reset='first', catalog_response=json.loads(catalog())) as (page, metrics):
        def route(route):
            query = route.request.post_data_json
            names = {f['PropertyName'] for f in query['Filters']}
            if query['Rows'] == 25 and 'TransactionType' not in names:
                route.fulfill(body=snapshot([],total=0)['raw'],content_type='application/json')
                return
            if query['Rows'] == size and 'TransactionType' in names:
                queries.append(('anchor',query))
                route.fulfill(body=stale_raw,content_type='application/json')
                return
            if query['Rows'] != 50:
                route.fallback()
                return
            queries.append(('probe',query))
            assert route.request.all_headers().get('authorization') == 'Bearer SYNTHETIC_MPN_TOKEN'
            first = query['First']
            raw = snapshot(parents if first == 0 else [], first=first,total=first+50)['raw']
            raw = raw.replace(b'"Payload":{', b'"Payload":{"Index":null,',1)
            route.fulfill(body=raw,content_type='application/json')
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run = scope_run()
        run['mpn'] = {'inventory_scope': DEBIT_NONZERO_INVENTORY}
        base = snapshot(parents)['request']
        with mpn_ui.AccountingUI(page,run,tmp_path) as ui:
            result = period_probe.scan(ui,expected,period_probe.period_plan(catalog(),2025),tmp_path,scoped=scoped,max_pages=3,
                          baseline_query=base,baseline_pins=mpn_ui.CURRENT_SOURCE_PINS)
            assert result['match']
        assert [(k,q['First'],q['Rows']) for k,q in queries] == [
            ('anchor',offset,size),('probe',0,50),('probe',50,50)]
        assert not metrics['detail']
        for kind, query in queries[1:]:
            assert 'TransactionDate' not in {f['PropertyName'] for f in query['Filters']}
            assert ('PeriodCode' in {f['PropertyName'] for f in query['Filters']}) is scoped
        path = tmp_path/'preparation-cardinality'
        receipt = json.loads((path/'receipt.json').read_text(encoding='utf-8'))
        assert receipt['reason'] == 'experimental_search_anchor'
        assert (path/'response.json').read_bytes() == stale_raw
        assert receipt['sha256'] == hashlib.sha256(stale_raw).hexdigest()
        assert receipt['request']['First'] == offset


@pytest.mark.parametrize('change', ['owner','language','sort','cancelled','extra','type','unaligned'])
def test_experimental_anchor_rejects_query_drift(change):
    from coretax_mpn import mpn_experimental_anchor_matches
    base = snapshot([])['request']
    anchor = deepcopy(base)
    anchor['First'] = 10
    if change == 'owner':
        anchor['TaxpayerAggregateIdentifier'] = '00000000-0000-4000-8000-000000000999'
    elif change == 'language':
        anchor['LanguageId'] = 'id-ID'
    elif change == 'sort':
        anchor['SortOrder'] = 1
    elif change == 'cancelled':
        anchor['Filters'][0]['Value'] = '1'
    elif change == 'extra':
        anchor['Filters'].append({'PropertyName':'PeriodCode','Value':'01012025','MatchMode':'equals'})
    elif change == 'type':
        anchor['Filters'][1]['Value'] = False
    else:
        anchor['First'] = 11
    assert not mpn_experimental_anchor_matches(anchor,base)


def test_rejected_experimental_page_remains_private(browser,tmp_path,monkeypatch):
    from coretax_mpn import DEBIT_NONZERO_INVENTORY
    import coretax_mpn_ui as mpn_ui
    from test_mpn_capture_browser import portal
    parents = source_rows(3)
    raw = snapshot(parents,total=54)['raw'].replace(b'"Payload":{',b'"Payload":{"Index":null,',1)
    with portal(browser,monkeypatch,direct_case='success',warm_search_first=10,
                catalog_response=json.loads(catalog())) as (page,metrics):
        def route(route):
            q=route.request.post_data_json
            if q['Rows']==50:
                route.fulfill(body=raw,content_type='application/json')
            elif 'TransactionType' in {f['PropertyName'] for f in q['Filters']}:
                route.fulfill(body=snapshot([],first=10,total=20)['raw'].replace(
                    b'"Payload":{',b'"Payload":{"Index":null,',1),content_type='application/json')
            else:
                route.fallback()
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run=scope_run()
        run['mpn']={'inventory_scope':DEBIT_NONZERO_INVENTORY}
        with mpn_ui.AccountingUI(page,run,tmp_path) as ui:
            with pytest.raises(MpnSafetyError):
                period_probe.scan(ui,{},period_probe.period_plan(catalog(),2025),tmp_path,scoped=False,max_pages=3,
                     baseline_query=snapshot([])['request'],baseline_pins=mpn_ui.CURRENT_SOURCE_PINS)
        receipt=json.loads((tmp_path/'diagnostic-receipt.json').read_text(encoding='utf-8'))
        assert receipt['pages'][0]['state']=='rejected'
        assert (tmp_path/'000001.json').read_bytes()==raw
        assert not metrics['detail']

@pytest.mark.parametrize('case', ['foreign_row','changed_pins','production'])
def test_warm_anchor_cannot_bypass_identity_or_production(browser,tmp_path,monkeypatch,case):
    from coretax_mpn import DEBIT_NONZERO_INVENTORY
    import coretax_mpn_ui as mpn_ui
    from test_mpn_capture_browser import portal
    parents = source_rows(1)
    if case == 'foreign_row':
        parents[0]['TaxpayerTIN'] = '0000000000000999'
    rows = parents if case == 'foreign_row' else []
    raw = snapshot(rows,first=10,total=20)['raw'].replace(
        b'"Payload":{',b'"Payload":{"Index":null,',1)
    with portal(browser,monkeypatch,direct_case='success',warm_search_first=10,
                catalog_response=json.loads(catalog())) as (page,metrics):
        def route(route):
            q = route.request.post_data_json
            if 'TransactionType' in {f['PropertyName'] for f in q['Filters']}:
                assert q['Rows']==10
                route.fulfill(body=raw,content_type='application/json')
            else:
                route.fallback()
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run=scope_run()
        run['mpn']={'inventory_scope':DEBIT_NONZERO_INVENTORY}
        with mpn_ui.AccountingUI(page,run,tmp_path) as ui:
            if case=='production':
                with pytest.raises(MpnUnsupported):
                    ui.open()
            else:
                pins={} if case=='changed_pins' else mpn_ui.CURRENT_SOURCE_PINS
                with pytest.raises(MpnSafetyError):
                    period_probe.scan(ui,{},period_probe.period_plan(catalog(),2025),tmp_path,scoped=False,max_pages=3,
                         baseline_query=snapshot([])['request'],baseline_pins=pins)
        assert not (tmp_path/'000001.json').exists()
        if case != 'changed_pins':
            assert not (tmp_path/'preparation-cardinality').exists()
        assert not metrics['detail']

@pytest.mark.parametrize('offset', [0,10,25,50,900])
@pytest.mark.parametrize('direct_api', [False,True])
def test_production_warm_search_requires_fresh_zero_offset(browser,tmp_path,monkeypatch,offset,direct_api):
    import hashlib
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import mpn_custody
    from test_mpn_capture_browser import portal
    from spt_desktop import diagnostics
    from test_diagnostics import records
    job=tmp_path/'job'
    job.mkdir()
    with portal(browser,monkeypatch,transaction_date_clear='valid',
                warm_search_first=offset,warm_reset='first',
                delayed_page_size=direct_api and offset==25) as (page,metrics):
        stale=[]
        def route(route):
            q=route.request.post_data_json
            if q['First']>0:
                raw=snapshot([],first=q['First'],total=q['First']+q['Rows'])['raw'].replace(
                    b'"Payload":{',b'"Payload":{"Index":null,',1)
                stale.append(raw)
                route.fulfill(body=raw,content_type='application/json')
            else:
                route.fallback()
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run=scope_run()
        with diagnostics.session(tmp_path/'log','worker') as log:
            collect_mpn(page,run,job,direct_api=direct_api)
            assert log.flush()
        value=run['mpn']
        assert run['complete'] and value['headers']==1
        assert page.evaluate('window.syntheticResetClicks')==(1 if offset else 0)
        assert page.evaluate('window.syntheticSearchClicks')==(3 if offset else 2)
        assert all(b['request']['First']==0 for b in value['bindings'] if b['kind']=='list')
        assert all('TransactionDate' not in {f['PropertyName'] for f in b['request']['Filters']}
                   for b in value['bindings'] if b['kind']=='list')
        with mpn_custody(run,job):
            pass
        events=records(tmp_path/'log')
        assert sum(e['event']=='mpn.pagination_reset_verified' for e in events)==(1 if offset else 0)
        if offset:
            private=job/'mpn'/value['attempt']/'stale-preparation'
            receipt=json.loads((private/'receipt.json').read_text(encoding='utf-8'))
            assert receipt['sha256']==hashlib.sha256(stale[0]).hexdigest()
            assert (private/'response.json').read_bytes()==stale[0]
            assert all('stale-preparation' not in e['path'] for e in value['evidence'])
        assert len(metrics['detail'])==1


@pytest.mark.parametrize('case', ['missing','disabled','ambiguous','ineffective','numbered'])
def test_first_page_reset_control_is_owned_bounded_and_required(browser,tmp_path,monkeypatch,case):
    from coretax_mpn_browser import collect_mpn
    from test_mpn_capture_browser import portal
    job=tmp_path/'job'
    job.mkdir()
    with portal(browser,monkeypatch,transaction_date_clear='valid',
                warm_search_first=10,warm_reset=case) as (page,metrics):
        def route(route):
            q=route.request.post_data_json
            if q['First']>0:
                raw=snapshot([],first=q['First'],total=q['First']+q['Rows'])['raw'].replace(
                    b'"Payload":{',b'"Payload":{"Index":null,',1)
                route.fulfill(body=raw,content_type='application/json')
            else:
                route.fallback()
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run=scope_run()
        if case=='ineffective':
            with pytest.raises(MpnSafetyError):
                collect_mpn(page,run,job)
        else:
            collect_mpn(page,run,job)
        assert run['complete'] is (case=='numbered')
        assert page.evaluate('window.syntheticResetClicks')==(1 if case in ('numbered','ineffective') else 0)
        if case!='numbered':
            assert not run['mpn']['evidence']
            assert not metrics['detail']

def test_alternative_period_operators_preserve_values_and_types():
    codes=['01012025','02022025']
    assert period_probe.alternative_rule('reversed',codes,2025)['Value']==list(reversed(codes))
    assert period_probe.alternative_rule('in',codes,2025)=={**period_probe.period_rule(codes),'MatchMode':'in'}
    assert period_probe.alternative_rule('suffix',codes,2025)=={
        'PropertyName':'PeriodCode','MatchMode':'endsWith','Value':'2025','CaseSensitive':True,'AsString':False}
    with pytest.raises(MpnUnsupported):
        period_probe.alternative_rule('unknown',codes,2025)


def test_single_period_partitions_repeat_zero_offset_in_owned_document(browser,tmp_path,monkeypatch):
    from coretax_mpn import DEBIT_NONZERO_INVENTORY
    import coretax_mpn_ui as mpn_ui
    from test_mpn_capture_browser import portal
    parents=source_rows(3)
    parents[0]['PeriodCode']='01012025'
    parents[1]['PeriodCode']='02022025'
    parents[2]['PeriodCode']='02022025'
    codes=['01012025','02022025','01032025']
    requests=[]
    with portal(browser,monkeypatch,direct_case='success',catalog_response=json.loads(catalog())) as (page,metrics):
        def route(route):
            q=route.request.post_data_json
            if q['Rows']!=50:
                route.fallback()
                return
            f=next(f for f in q['Filters'] if f['PropertyName']=='PeriodCode')
            assert f['MatchMode']=='equals' and type(f['Value']) is str
            requests.append((f['Value'],q['First']))
            rows=[r for r in parents if r['PeriodCode']==f['Value']] if q['First']==0 else []
            raw=snapshot(rows,first=q['First'],total=q['First']+50)['raw'].replace(
                b'"Payload":{',b'"Payload":{"Index":null,',1)
            route.fulfill(body=raw,content_type='application/json')
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run=scope_run()
        run['mpn']={'inventory_scope':DEBIT_NONZERO_INVENTORY}
        base=snapshot([])['request']
        with mpn_ui.AccountingUI(page,run,tmp_path) as ui:
            for i,code in enumerate(codes):
                directory=tmp_path/str(i)
                directory.mkdir()
                expected={r['RecordId']:_source_digest(r) for r in parents if r['PeriodCode']==code}
                result=period_probe.scan(ui,expected,period_probe.period_plan(catalog(),2025),directory,scoped=True,max_pages=3,
                            baseline_query=base,baseline_pins=mpn_ui.CURRENT_SOURCE_PINS,
                            candidate_rule=period_probe.period_rule([code]),prepared=i>0,expected_code=code)
                assert result['match']
                assert result['actual_parents']==len(expected)
        assert requests==[(code,first) for code in codes for first in (0,50)]
        assert not metrics['detail']


@pytest.mark.parametrize('case', [
    'match', 'catalog_gap', 'all_years_mismatch', 'partition_refused', 'no_match', 'stop_at_end', 'stop_after_partitions',
])
def test_probe_summary_keeps_experimental_results_separate(case, tmp_path, monkeypatch):
    """Exercise the coordinator without any live portal traffic."""
    from contextlib import contextmanager
    from io import BytesIO

    import coretax_mpn_ui as mpn_ui

    run = scope_run()
    parents = source_rows(2)
    parents[0]['PeriodCode'] = '01012025'
    parents[1]['PeriodCode'] = '01012024'
    if case == 'catalog_gap':
        parents[0]['PeriodCode'] = '04042025'  # Not in the held catalog.
    first = snapshot(parents)
    bindings = [
        {'path': 'catalog.json', 'kind': 'catalog'},
        {'path': 'list.json', 'kind': 'list', 'request': first['request']},
    ]
    run.update(complete=True, year=2025, mpn={
        'status': 'COMPLETE', 'source_pins': {'synthetic': 'pin'},
        'headers': len(parents), 'bindings': bindings,
    })
    original = deepcopy(run)
    calls = []
    opened = []
    stop_requested = False

    def check_cancel():
        if stop_requested:
            raise KeyboardInterrupt

    expected_cancel = check_cancel if case.startswith('stop_') else None

    @contextmanager
    def custody(current, directory, **kwargs):
        nonlocal stop_requested
        assert kwargs.get('check_cancel') is expected_cancel
        assert current is run and directory == tmp_path
        yield [
            (bindings[0], BytesIO(catalog())),
            (bindings[1], BytesIO(first['raw'])),
        ]

        if case == 'stop_after_partitions' and calls:
            stop_requested = True

    @contextmanager
    def ui(page, candidate, directory, *, check_cancel=None):
        nonlocal stop_requested
        assert check_cancel is expected_cancel
        assert candidate is not run
        assert candidate['mpn'] == {'inventory_scope': period_probe.DEBIT_NONZERO_INVENTORY}
        assert directory.is_dir()
        opened.append(directory.name)
        try:
            yield object()
        finally:
            if case == 'stop_at_end' and directory.name == 'period-suffix-50':
                stop_requested = True

    def candidate_scan(_ui, expected, plan, directory, **options):
        assert options.get('check_cancel') is expected_cancel
        assert directory.is_dir()
        assert options['baseline_query'] == first['request']
        assert options['baseline_pins'] == original['mpn']['source_pins']
        calls.append((directory.parent.name, directory.name, options))
        kind = directory.name
        if kind == 'all-years-50':
            assert not options['scoped']
            assert set(expected) == {parent['RecordId'] for parent in parents}
        else:
            assert options['scoped']
            selected = options.get('expected_code')
            if selected:
                assert selected in plan['codes']
                assert options['candidate_rule'] == period_probe.period_rule([selected])
                assert options['prepared'] == (kind == '002')
                if case == 'partition_refused':
                    raise MpnUnsupported('synthetic partition refusal')
            else:
                assert set(expected) == {parents[0]['RecordId']}
                if kind == 'period-suffix-50':
                    raise MpnUnsupported('synthetic unsupported suffix')
        mismatch = (kind == 'all-years-50' and case == 'all_years_mismatch'
                    or kind != 'all-years-50' and case == 'no_match')
        return {**period_probe.compare(expected, {} if mismatch else expected),
                'pages': 1, 'bytes': 100, 'seconds': 0.25}

    monkeypatch.setattr(period_probe, 'mpn_custody', custody)
    monkeypatch.setattr(mpn_ui, 'AccountingUI', ui)
    monkeypatch.setattr(period_probe, 'scan', candidate_scan)
    root = tmp_path / 'mpn-period-probe'
    if expected_cancel:
        with pytest.raises(KeyboardInterrupt):
            period_probe.run_period_probe(None, run, tmp_path, max_pages=5, check_cancel=check_cancel)
        if case == 'stop_after_partitions':
            assert not (root / 'period-single-equals').exists()
            assert opened == ['all-years-50']
        else:
            assert calls[-1][1] == 'period-suffix-50'
        assert run == original
        assert not (root / 'summary.json').exists()
        return

    report = period_probe.run_period_probe(None, run, tmp_path, max_pages=5)
    assert json.loads((root / 'summary.json').read_text(encoding='utf-8')) == report
    assert run == original
    assert report['production_scope_changed'] is False
    assert report['baseline_parents'] == 2
    assert report['baseline_year_parents'] == 1
    if case == 'all_years_mismatch':
        assert report['status'] == 'NOT_PROVEN'
        assert report['failed_phase'] == 'all-years-50'
        assert [name for _, name, _ in calls] == ['all-years-50']
    elif case == 'catalog_gap':
        assert report['baseline_uncovered_parents'] == 1
        assert report['status'] == 'NOT_PROVEN'
        assert report['period-or-50'] == {'status': 'BLOCKED_CATALOG_COVERAGE'}
        assert [name for _, name, _ in calls] == ['all-years-50']
    else:
        single = report['period-single-equals']
        if case == 'partition_refused':
            assert single == {'status': 'NOT_PROVEN', 'failure_type': 'MpnUnsupported',
                              'completed_codes': 0}
        else:
            assert single['tested_codes'] == 2
            assert single['pages'] == 2
            assert single['actual_parents'] == (0 if case == 'no_match' else 1)
            assert single['complete_scan'] is (case == 'match')
            assert [opts['expected_code'] for parent, _, opts in calls
                    if parent == 'period-single-equals'] == ['01012025', '01032025']
        assert report['status'] == ('NOT_PROVEN' if case == 'no_match' else 'MATCH')
        assert report['period-in-50']['match'] is (case != 'no_match')
        assert report['period-suffix-50']['status'] == 'NOT_PROVEN'


def test_probe_refuses_partial_baseline_and_preserves_existing_receipt(tmp_path):

    run = {'complete': False, 'mpn': {'status': 'PARTIAL'}}
    report = period_probe.run_period_probe(None, run, tmp_path, max_pages=1)
    assert report == {
        'format': 'mpn-period-probe-v1', 'production_scope_changed': False,
        'status': 'NOT_PROVEN', 'failed_phase': 'baseline', 'failure_type': 'MpnUnsupported',
    }
    receipt = tmp_path / 'mpn-period-probe' / 'summary.json'
    original = receipt.read_bytes()
    repeated = period_probe.run_period_probe(None, run, tmp_path, max_pages=1)
    assert repeated['status'] == 'NOT_PROVEN'
    assert repeated['failed_phase'] == 'output_setup'
    assert repeated['failure_type'] == 'FileExistsError'
    assert receipt.read_bytes() == original


def test_probe_summary_write_error_preserves_complete_capture(tmp_path, monkeypatch, capsys):
    import coretax_browser

    run = {'complete': True, 'mpn': {'status': 'COMPLETE'}}
    original = deepcopy(run)

    def missing_baseline(*args, **kwargs):
        raise MpnUnsupported('synthetic baseline refusal')

    def fail_write(path, report):
        assert path == tmp_path / 'mpn-period-probe' / 'summary.json'
        raise PermissionError('private-path-placeholder')

    monkeypatch.setattr(period_probe, 'baseline', missing_baseline)
    monkeypatch.setattr(coretax_browser, '_atomic_checkpoint', fail_write)
    report = period_probe.run_period_probe(None, run, tmp_path, max_pages=1)
    assert report['status'] == 'NOT_PROVEN'
    assert report['failed_phase'] == 'summary'
    assert report['failure_type'] == 'PermissionError'
    assert run == original
    assert 'private-path-placeholder' not in capsys.readouterr().out
    assert not (tmp_path / 'mpn-period-probe' / 'summary.json').exists()


def test_stopped_probe_does_not_open_browser_or_create_receipt(tmp_path):
    def stopped():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        period_probe.run_period_probe(None, {}, tmp_path, max_pages=1, check_cancel=stopped)
    assert not (tmp_path / 'mpn-period-probe').exists()


def test_stopped_probe_scan_does_not_open_accounting(tmp_path):
    def stopped():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        period_probe.scan(None, {}, {}, tmp_path, scoped=False, max_pages=1, check_cancel=stopped)


@pytest.mark.parametrize('year', [1899, 2101, True, '2025'])
def test_catalog_and_suffix_refuse_same_out_of_bounds_year(year):
    with pytest.raises(MpnUnsupported, match='probe year'):
        period_probe.period_plan(b'invalid', year)
    with pytest.raises(MpnUnsupported, match='suffix year'):
        period_probe.alternative_rule('suffix', [], year)


@pytest.mark.parametrize('stop_at, match, missing', [
    ('custody', True, 0), ('custody', True, 1), ('ui', True, 0), ('ui', False, 0),
])
def test_guarded_stop_after_context_exit(tmp_path, monkeypatch, stop_at, match, missing):
    from contextlib import contextmanager

    import coretax_mpn_ui as mpn_ui

    run = scope_run()
    run.update(year=2025, mpn={
        'inventory_complete': True, 'details_complete': True, 'audit': [],
        'year_scope_mode': 'guarded-in-v1', 'source_pins': {}, 'attempt': 'synthetic',
    })
    original = deepcopy(run)
    (tmp_path / 'mpn' / 'synthetic').mkdir(parents=True)
    stopped = False
    ui_opened = False

    def stop_callback():
        if stopped:
            raise KeyboardInterrupt

    @contextmanager
    def ui(page, candidate, directory, *, check_cancel):
        nonlocal stopped, ui_opened
        assert check_cancel is stop_callback
        ui_opened = True
        yield object()
        stopped = True

    def scan(*args, **kwargs):
        assert kwargs['check_cancel'] is stop_callback
        return {'match': match}

    @contextmanager
    def custody(candidate, folder, *, check_cancel):
        nonlocal stopped
        assert check_cancel is stop_callback
        yield []
        if stop_at == 'custody':
            stopped = True

    inventory = ({'codes': ['01012025']}, {}, {}, missing, {}, 'synthetic')
    monkeypatch.setattr(period_probe, 'mpn_custody', custody)
    monkeypatch.setattr(period_probe, 'held_scope_inventory', lambda *a: inventory)
    monkeypatch.setattr(mpn_ui, 'AccountingUI', ui)
    monkeypatch.setattr(period_probe, 'scan', scan)
    # No receipt: a premature read would raise FileNotFoundError instead.
    with pytest.raises(KeyboardInterrupt):
        period_probe.guarded_year_scope(None, run, tmp_path, max_pages=1, check_cancel=stop_callback)
    assert stopped and run == original
    if stop_at == 'custody':
        assert not (tmp_path / 'mpn' / 'synthetic' / 'year-scope').exists()
        assert not ui_opened


def test_baseline_stop_between_held_inventory_reads_closes_custody(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from io import BytesIO

    first, second = BytesIO(catalog()), BytesIO(catalog())
    bindings = [{'kind': 'catalog', 'path': str(i)} for i in range(2)]
    run = {'complete': True, 'year': 2025,
           'mpn': {'status': 'COMPLETE', 'bindings': bindings}}
    released = False

    @contextmanager
    def custody(*args, **kwargs):
        nonlocal released
        try:
            yield list(zip(bindings, (first, second)))
        finally:
            released = True

    def stop_after_first():
        if first.tell():
            raise KeyboardInterrupt

    monkeypatch.setattr(period_probe, 'mpn_custody', custody)
    with pytest.raises(KeyboardInterrupt):
        period_probe.baseline(run, tmp_path, check_cancel=stop_after_first)

    assert first.tell() > 0
    assert second.tell() == 0
    assert released


def test_pending_stop_takes_priority_over_probe_output_setup_error(tmp_path, monkeypatch, capsys):
    from pathlib import Path

    stopped = False
    original_mkdir = Path.mkdir
    root = tmp_path / 'mpn-period-probe'

    def mkdir(path, *args, **kwargs):
        nonlocal stopped
        if path == root:
            stopped = True
            raise PermissionError('synthetic refusal')
        return original_mkdir(path, *args, **kwargs)

    def stop_if_requested():
        if stopped:
            raise KeyboardInterrupt

    monkeypatch.setattr(Path, 'mkdir', mkdir)
    with pytest.raises(KeyboardInterrupt):
        period_probe.run_period_probe(None, {}, tmp_path, max_pages=1, check_cancel=stop_if_requested)

    assert stopped
    assert not capsys.readouterr().out
    assert not root.exists()
