"""Direct page acquisition retains the existing original-packet contracts."""
from copy import deepcopy

import pytest

import coretax
import coretax_browser as driver
import coretax_corporate as observer
import coretax_json as adapter
from coretax_json_capture import DetailJsonCapture, checkpoint_bodies
from l11a_observer_fixture import Fixture as L11Fixture, ASSET
import support_json_corpus as corpus
from test_corporate_l10a_native import Fixture as L10Fixture, GRID, FRAME, row, _table_contract_complete
from test_corporate_l11a_native import DETAIL, GRIDS, ENDPOINTS, entertainment_inputs, packets, request
from test_corporate_l11a_observer import open_selected
from test_json_hybrid_native import browser as browser


def prepare(page):
    page.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
        JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}))""")


class DirectL10(L10Fixture):
    def __init__(self, browser, monkeypatch, *, total=63, size=50, defect=None):
        self.direct = []
        self.direct_queries = []
        self.total, self.direct_defect = total, defect
        super().__init__(browser, monkeypatch, page_size=size)
        self.rows = [{**row(Name=f'SYNTHETIC {i}'), 'Index': 0} for i in range(total)]

    def document(self):
        source = super().document()
        if self.direct_defect == 'unreviewed-query':
            source = source.replace(';q.First=first;', ';q.First=first;q.SortField="Name";')
        return source

    def route(self, route):
        req = route.request
        if req.url == GRID and self.direct_defect == 'unreviewed-query':
            return route.fulfill(content_type='application/json', body=corpus.wire({
                'IsSuccessful': True, 'Payload': {'Data': self.rows[:50], 'TotalRecords': 63, 'Index': None}}))
        if req.url == GRID and req.header_value('authorization') is not None:
            query = req.post_data_json
            self.requests.append((req.url, req.method))
            self.direct.append(query['First'])
            self.direct_queries.append(query)
            if self.direct_defect == 'http':
                return route.fulfill(status=503, content_type='application/json', body='{}')
            if self.direct_defect == 'auth':
                return route.fulfill(status=403, content_type='application/json', body='{}')
            if self.direct_defect == 'changed-total':
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'Data': self.rows[50:], 'TotalRecords': 64, 'Index': None}}))
            if self.direct_defect == 'changed-total-bad-shape':
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'Data': 'SYNTHETIC UNSUPPORTED SHAPE',
                        'TotalRecords': 64, 'Extra': True}}))
            if self.direct_defect == 'short':
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'Data': self.rows[50:-1], 'TotalRecords': 63, 'Index': None}}))
            if self.direct_defect == 'probe-short' and query['Rows'] == 100:
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'Data': self.rows[:10],
                        'TotalRecords': self.total, 'Index': None}}))
            if self.direct_defect == 'probe-prefix' and query['Rows'] == 100:
                rows = deepcopy(self.rows[:min(query['Rows'], self.total)])
                rows[0]['Name'] = 'SYNTHETIC CHANGED PREFIX'
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'Data': rows,
                        'TotalRecords': self.total, 'Index': None}}))
            first = query['First']
            count = 0 if first >= self.total else min(query['Rows'], self.total - first)
            return route.fulfill(content_type='application/json', body=corpus.wire({
                'IsSuccessful': True, 'Payload': {'Data': self.rows[first:first + count],
                    'TotalRecords': self.total, 'Index': None}}))
        return super().route(route)


@pytest.mark.parametrize('total,size,expected', [
    (31,50,[]),(63,50,[0]),(21,10,[0]),(125,10,[0,100]),
])
def test_l10a_direct_uses_seed_once_and_original_replay(browser,tmp_path,monkeypatch,total,size,expected):
    fixture = DirectL10(browser,monkeypatch,total=total,size=size)
    try:
        with DetailJsonCapture(fixture.context,fixture.page,fixture.record,corpus.SCOPE,tmp_path,
                               l3b_api_first=True) as capture:
            page = open_selected(fixture,capture)
            prepare(page)
            forms = observer.observe_forms(page,fixture.record,corpus.SCOPE,capture,approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest = capture.drain()
            assert manifest['complete']
            original = list(capture.iter_bodies())
            assert fixture.direct == expected
            assert fixture.requests.count((GRID,'POST')) == 1 + len(expected)
            if total >= 100:
                assert [q['Rows'] for q in fixture.direct_queries] == [100, 100]
            result = adapter.adapt_corporate_detail(original,fixture.record,corpus.SCOPE,forms)
            assert result['eligible'] and _table_contract_complete(result,forms),result['reason']
            section = next(s for s in result['sections'] if s['name']=='L10-A')
            assert section['tables'][0]['body_row_count']==total
            assert [r[0] for r in section['tables'][0]['rows']]==[f'SYNTHETIC {i}' for i in range(total)]
            fixture.record['detail_url']=FRAME
            held=checkpoint_bodies(tmp_path,manifest,fixture.record,corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held,fixture.record,corpus.SCOPE,forms)==result
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            assert fixture.unexpected==[]
    finally:
        fixture.close()


@pytest.mark.parametrize('defect', ['http','auth','changed-total','changed-total-bad-shape',
    'short','page-cap','unreviewed-query'])
def test_l10a_direct_refusal_never_claims_native(browser,tmp_path,monkeypatch,defect):
    fixture=DirectL10(browser,monkeypatch,defect=defect)
    try:
        with DetailJsonCapture(fixture.context,fixture.page,fixture.record,corpus.SCOPE,tmp_path,
                               l3b_api_first=True) as capture:
            page=open_selected(fixture,capture)
            prepare(page)
            def observe():
                return observer.observe_forms(page,fixture.record,corpus.SCOPE,capture,
                    approved_digest=fixture.pins[ASSET],max_pages=1 if defect=='page-cap' else 1000)
            if defect in ('changed-total','changed-total-bad-shape'):
                with pytest.raises(adapter.JsonSafetyError,match='total changed'):
                    observe()
                return
            assert observe() is None
            manifest=capture.drain()
            if defect=='auth':
                assert 'authorization-rejected' in manifest['reasons']
            expected = {
                'http': [0], 'auth': [0], 'short': [0, 50],
            }.get(defect, [])
            assert fixture.direct == expected
            assert page.evaluate('window.forbiddenClicks') == 0
    finally:
        fixture.close()


@pytest.mark.parametrize('defect', ['probe-short', 'probe-prefix'])
def test_l10a_probe_rejection_falls_back_to_seed_size(
        browser, tmp_path, monkeypatch, defect):
    fixture = DirectL10(browser, monkeypatch, total=25, size=10, defect=defect)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path,
                               l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            prepare(page)
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest = capture.drain()
            assert manifest['complete']
            assert fixture.direct == [0, 10, 20]
            assert fixture.requests.count((GRID, 'POST')) == 4
            original = list(capture.iter_bodies())
            result = adapter.adapt_corporate_detail(original, fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and _table_contract_complete(result, forms), result['reason']
            section = next(s for s in result['sections'] if s['name'] == 'L10-A')
            assert section['tables'][0]['body_row_count'] == 25
            assert [r[0] for r in section['tables'][0]['rows']] == [
                f'SYNTHETIC {i}' for i in range(25)]
            fixture.record['detail_url'] = FRAME
            held = checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held, fixture.record, corpus.SCOPE, forms) == result
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            assert fixture.unexpected == []
    finally:
        fixture.close()


class DirectL11(L11Fixture):
    def __init__(self,browser,monkeypatch,*,initial=250,defect=None):
        self.initial, self.direct_defect, self.direct = initial,defect,[]
        self.direct_queries = []
        super().__init__(browser,monkeypatch,transport='none')
        form,pages=entertainment_inputs()
        sample=pages[ENDPOINTS[1]][0]['data'][0]
        rows=[{**deepcopy(sample),'RecordId':f'synthetic-{i}','Description':f'SYNTHETIC {i}'} for i in range(285)]
        self.rows = rows
        pages[ENDPOINTS[1]]=[{'offset':n,'rows':50,'total':285,'data':rows[n:n+50]} for n in range(0,285,50)]
        raw=packets(transport='none',form=form,pages=pages)
        self.grid_raw={(p['context']['url'],p['context']['request_json']['First']):p['body']
                       for p in raw if p['context']['url'] in GRIDS.values()}
        self.raw=raw[0]['body']

    def document(self):
        return super().document().replace('req.First=first;', 'req.First=first;if(index===1)req.Rows=50;').replace(
            'active.forEach(index=>moveL11A(index,0))',
            f'active.forEach(index=>moveL11A(index,index===1?{self.initial}:0))')

    def route(self,route):
        req=route.request
        if req.url not in GRIDS.values():
            return super().route(route)
        self.requests.append((req.url,req.method))
        q=req.post_data_json
        if req.url==GRIDS[ENDPOINTS[1]]:
            assert q=={**request(q['First']),'Rows':q['Rows']}
            if q['Rows']==100:
                assert q['First'] in range(0,285,100)
            else:
                assert q['Rows']==50 and q['First'] in range(0,285,50)
        else:
            assert q=={**request(q['First']),'Rows':10}
        if req.header_value('authorization') is not None:
            self.direct.append((req.url,q['First']))
            self.direct_queries.append(q)
            if self.direct_defect=='auth':
                return route.fulfill(status=403,content_type='application/json',body='{}')
        if req.url==GRIDS[ENDPOINTS[1]]:
            total=285
            first=q['First']
            data=deepcopy(self.rows[first:first+q['Rows']])
            if self.direct_defect=='probe-short' and q['Rows']==100:
                data=deepcopy(self.rows[:10])
            if self.direct_defect=='probe-prefix' and q['Rows']==100:
                data=deepcopy(self.rows[:min(q['Rows'],total)])
                data[0]['Description']='SYNTHETIC CHANGED PREFIX'
            if self.direct_defect=='changed-total' and first==0:
                total=286
            raw=corpus.wire({'IsSuccessful':True,'Payload':{
                'TotalRecords':total,'Data':data,'Index':None}}).encode()
        else:
            raw=self.grid_raw[(req.url,q['First'])]
        return route.fulfill(content_type='application/json',body=raw)


@pytest.mark.parametrize('initial',[0,250])
def test_l11a_direct_285_rows_reuses_seed_without_rewind(browser,tmp_path,monkeypatch,initial):
    fixture=DirectL11(browser,monkeypatch,initial=initial)
    try:
        with DetailJsonCapture(fixture.context,fixture.page,fixture.record,corpus.SCOPE,tmp_path,
                               l3b_api_first=True) as capture:
            page=open_selected(fixture,capture)
            prepare(page)
            forms=observer.observe_forms(page,fixture.record,corpus.SCOPE,capture,approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest=capture.drain()
            assert manifest['complete']
            originals=list(capture.iter_bodies())
            endpoint=GRIDS[ENDPOINTS[1]]
            if initial==0:
                assert fixture.direct==[(endpoint,0),(endpoint,100),(endpoint,200)]
                assert fixture.requests.count((endpoint,'POST'))==4
                assert len(originals)==8 # primary plus seven captured grid responses
            else:
                assert fixture.direct==[(endpoint,n) for n in range(0,285,50) if n!=initial]
                assert fixture.requests.count((endpoint,'POST'))==6
                assert len(originals)==10 # primary plus nine grid responses
            result=adapter.adapt_corporate_detail(originals,fixture.record,corpus.SCOPE,forms)
            assert result['eligible'] and driver._reviewed_corporate_field_contracts_complete(forms=forms,decoded=result),result['reason']
            section=next(s for s in result['sections'] if s['name']=='L11-A')
            assert [t['body_row_count'] for t in section['tables']]==[0,285,0,0,0]
            assert [r[-1] for r in section['tables'][1]['rows']]==[f'SYNTHETIC {i}' for i in range(285)]
            fixture.record['detail_url']=DETAIL
            held=checkpoint_bodies(tmp_path,manifest,fixture.record,corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held,fixture.record,corpus.SCOPE,forms)==result
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            assert fixture.unexpected==[]
        fixture.record.update(capture_complete=True,sections=result['sections'])
        run={'npwp':corpus.NPWP,'year':2025,'year_basis':'period','inventory_complete':True,
             'complete':True,'errors':[],'records':[fixture.record]}
        coretax.save_output(run,tmp_path/'export')
        coretax.verify_outputs(run,tmp_path/'export')
    finally:
        fixture.close()


@pytest.mark.parametrize('defect', ['probe-short', 'probe-prefix'])
def test_l11a_probe_rejection_falls_back_to_seed_size(
        browser, tmp_path, monkeypatch, defect):
    fixture = DirectL11(browser, monkeypatch, initial=0, defect=defect)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path,
                               l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            prepare(page)
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest = capture.drain()
            assert manifest['complete']
            endpoint = GRIDS[ENDPOINTS[1]]
            assert fixture.direct == [
                (endpoint, n) for n in (0, 50, 100, 150, 200, 250)]
            assert fixture.requests.count((endpoint, 'POST')) == 7
            originals = list(capture.iter_bodies())
            assert len(originals) == 11
            result = adapter.adapt_corporate_detail(
                originals, fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and driver._reviewed_corporate_field_contracts_complete(
                forms=forms, decoded=result), result['reason']
            section = next(s for s in result['sections'] if s['name'] == 'L11-A')
            assert [t['body_row_count'] for t in section['tables']] == [0, 285, 0, 0, 0]
            assert [r[-1] for r in section['tables'][1]['rows']] == [
                f'SYNTHETIC {i}' for i in range(285)]
            fixture.record['detail_url'] = DETAIL
            held = checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held, fixture.record, corpus.SCOPE, forms) == result
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            assert fixture.unexpected == []
    finally:
        fixture.close()



@pytest.mark.parametrize('defect',['auth','changed-total'])
def test_l11a_direct_refuses_authorization_and_total_change(browser,tmp_path,monkeypatch,defect):
    fixture=DirectL11(browser,monkeypatch,defect=defect)
    try:
        with DetailJsonCapture(fixture.context,fixture.page,fixture.record,corpus.SCOPE,tmp_path,
                               l3b_api_first=True) as capture:
            page=open_selected(fixture,capture)
            prepare(page)
            def observe():
                return observer.observe_forms(page,fixture.record,corpus.SCOPE,capture,
                    approved_digest=fixture.pins[ASSET])
            if defect=='changed-total':
                with pytest.raises(adapter.JsonSafetyError,match='total changed'):
                    observe()
            else:
                assert observe() is None
                assert 'authorization-rejected' in capture.drain()['reasons']
            assert fixture.direct==[(GRIDS[ENDPOINTS[1]],0)]
            assert page.evaluate('window.forbiddenClicks')==0
    finally:
        fixture.close()


def test_direct_grid_refuses_unknown_endpoint_before_network(browser,tmp_path,monkeypatch):
    fixture=DirectL10(browser,monkeypatch)
    try:
        with DetailJsonCapture(fixture.context,fixture.page,fixture.record,corpus.SCOPE,tmp_path,
                               l3b_api_first=True) as capture:
            page=open_selected(fixture,capture)
            from time import monotonic
            assert not capture.acquire_reviewed_grid(page.locator('p-table'),fixture.record,
                GRID+'/synthetic-unreviewed',1000,None,monotonic()+30)
            assert fixture.direct==[]
    finally:
        fixture.close()



@pytest.mark.parametrize('defect', ['disabled-pilot','prior-result','no-owner','deadline','guard','ambiguous','identity','method',
    'seed-missing','payload','empty-null','overflow','pre-dispatch-owner','direct-missing',
    'bytes','final-owner','extra-request','cleanup','driver-error','driver-stop','driver-binding',
    'between-pages','l11-empty-null'])
def test_reviewed_grid_protocol_refusals_and_original_byte_gate(monkeypatch, tmp_path, defect):
    """Fast protocol doubles cover refusal boundaries not driven by browser fixtures."""
    from playwright.sync_api import Error as PlaywrightError
    from time import monotonic
    from types import SimpleNamespace
    from coretax_l3b_native import _reviewed_url
    from spt_desktop import diagnostics
    from test_corporate_l10a_projection import selected, request as seed_request
    record=selected()
    route,_=_reviewed_url(record)
    seed=_reviewed_protocol_seed(defect, seed_request)
    total=_reviewed_protocol_total(defect)
    endpoint=_reviewed_protocol_endpoint(defect)
    clock=[0.]
    if defect=='between-pages':
        def monotonic():
            return clock[0]
        monkeypatch.setattr('coretax_json_capture.time', SimpleNamespace(monotonic=monotonic))
    def wire(first, rows=50):
        payload={'Data': None if total==0 else [{}]*max(0,min(rows,total-first)),
                 'TotalRecords':total,'Index':None}
        if defect=='payload':
            payload['Index']=1
        return corpus.wire({'IsSuccessful':True,'Payload':payload}).encode()
    def observation(q,sequence):
        return {'url':endpoint,'method':'GET' if defect=='method' else 'POST',
                'frame_url':route,'sequence':sequence,'request_json':q,'status':200}
    obs=[observation(seed,1)]
    if defect=='ambiguous':
        obs.append(observation(seed,2))
    counters={'guard':0,'dispatch':0,'dispose':0}
    reports=[]
    def dispose():
        counters['dispose']+=1
        if defect=='cleanup':
            raise RuntimeError('synthetic cleanup')
    def evaluate(js,spec):
        if not js.startswith('async'):
            counters['guard']+=1
            return counters['guard']!= {'guard':1,'pre-dispatch-owner':3,'final-owner':5}.get(defect)
        counters['dispatch']+=1
        if defect in ('driver-error','driver-stop','driver-binding'):
            raise PlaywrightError('synthetic driver failure')
        q=spec['body']
        obs.append(observation(q,len(obs)+1))
        fake._seen+=1
        if defect=='extra-request':
            obs.append(observation(q,len(obs)+1))
        raw=wire(q['First'], q['Rows']).decode()
        return {'status':200,'raw':raw+' ' if defect=='bytes' else raw}
    def take(url,q,method,deadline,check_cancel,*,after):
        if defect=='seed-missing' and q==seed or defect=='direct-missing' and q!=seed:
            return None
        if defect=='between-pages' and q!=seed:
            clock[0]=31.
        return wire(q['First'], q['Rows'])
    def stop(*args):
        if defect=='driver-stop' and counters['dispatch']:
            raise KeyboardInterrupt
    def verify():
        if defect=='driver-binding' and counters['dispatch']:
            raise adapter.JsonSafetyError('synthetic document changed')
    page=object()
    fake=SimpleNamespace(l3b_api_first=defect!='disabled-pilot',_result={} if defect=='prior-result' else None,_reasons=[],_bound_url=route,
        record_id=record['record_id'],_bound=page,context=SimpleNamespace(_spt_financial_route_policy='service_workers_blocked'),
        _component_document=SimpleNamespace(evaluate=evaluate),_seen=len(obs),_limits={'responses':1024},
        _verify_binding=verify,_cancel=stop,observe_component_lifetime=lambda **kw:{},
        request_observations=lambda:list(obs),_l3b_take_packet=take,_reason=lambda value:None,
        report_reviewed_grid_progress=lambda *args,**kwargs: reports.append((args,kwargs)))
    table=SimpleNamespace(page=page,element_handle=lambda **kw:None if defect=='no-owner' else SimpleNamespace(dispose=dispose))
    def acquire():
        return DetailJsonCapture.acquire_reviewed_grid(fake,table,record,endpoint,1000,None,
            monotonic()+(-1 if defect=='deadline' else 30))
    diag_root = tmp_path / 'diag'
    with diagnostics.session(diag_root, 'worker') as log:
        if defect=='driver-stop':
            with pytest.raises(KeyboardInterrupt):
                acquire()
        elif defect in ('identity','bytes','driver-binding'):
            with pytest.raises(adapter.JsonSafetyError):
                acquire()
        else:
            assert acquire() is (defect in ('empty-null','cleanup'))
        assert log.flush()
    assert counters['dispose']==(0 if defect in ('disabled-pilot','prior-result','no-owner') else 1)
    assert counters['dispatch']==(1 if defect in ('direct-missing','bytes','final-owner','extra-request',
        'cleanup','driver-error','driver-stop','driver-binding','between-pages') else 0)
    _assert_reviewed_protocol_reports(defect, reports)
    _assert_reviewed_protocol_ordinal(defect, diag_root)


def test_reviewed_grid_roles_keep_numeric_ordinals():
    from coretax_json_capture import _reviewed_grid_roles
    roles=_reviewed_grid_roles()
    assert sorted((role[4], role[3]) for role in roles.values())==[
        ('L10-A',1),('L11-A',1),('L11-A',2),('L11-A',3),('L11-A',5),('L4',1)]


def test_early_reviewed_grid_refusals_keep_ordinal_diagnostics(tmp_path):
    """Disowned early refusals still emit their numeric grid ordinal."""
    from time import monotonic
    from types import SimpleNamespace
    from coretax_l3b_native import _reviewed_url
    from spt_desktop import diagnostics
    from test_corporate_l10a_projection import selected
    from test_diagnostics import records as diagnostic_records
    record=selected()
    route,_=_reviewed_url(record)
    page=object()
    table=SimpleNamespace(page=page,element_handle=lambda **kw:SimpleNamespace(dispose=lambda:None))
    for defect, attribute, value in (('disabled-pilot','l3b_api_first',False),('prior-result','_result',{})):
        fake=SimpleNamespace(l3b_api_first=True,_result=None,_reasons=[],_bound_url=route,
            record_id=record['record_id'],_bound=page,context=SimpleNamespace(_spt_financial_route_policy='service_workers_blocked'),
            _component_document=SimpleNamespace(),_seen=0,_limits={'responses':1024},
            _verify_binding=lambda:None,_cancel=lambda *a:None,observe_component_lifetime=lambda **kw:None,
            request_observations=lambda:[])
        setattr(fake,attribute,value)
        root=tmp_path/defect
        with diagnostics.session(root,'worker') as log:
            assert DetailJsonCapture.acquire_reviewed_grid(fake,table,record,GRID,1000,None,
                monotonic()+30) is False
            assert log.flush()
        rows=[row for row in diagnostic_records(root) if row['event']=='corporate.l10a_direct_acquisition']
        assert len(rows)==1 and rows[0]['table_ordinal']==1 and rows[0]['status']=='PARTIAL'


def _assert_reviewed_protocol_ordinal(defect, diag_root):
    from test_diagnostics import records as diagnostic_records
    event={'l11-empty-null':'corporate.l11a_direct_acquisition'}.get(
        defect, 'corporate.l10a_direct_acquisition')
    rows=[row for row in diagnostic_records(diag_root) if row['event']==event]
    assert len(rows)==1 and rows[0]['table_ordinal']==1


def _reviewed_protocol_seed(defect, seed_request):
    seed={**seed_request(),'Rows':50}
    if defect=='identity':
        seed['ReturnSheetRecordId']='synthetic-foreign'
    if defect=='overflow':
        seed['First']=100
    return seed


def _reviewed_protocol_total(defect):
    if defect in ('empty-null','l11-empty-null'):
        return 0
    if defect=='between-pages':
        return 113
    return 63


def _reviewed_protocol_endpoint(defect):
    return GRIDS[ENDPOINTS[0]] if defect=='l11-empty-null' else GRID


def _assert_reviewed_protocol_reports(defect, reports):
    expected={
        'empty-null':[(('L10-A',1,1),{})],
        'cleanup':[(('L10-A',1,1),{})],
        'bytes':[],
        'driver-stop':[],
        'driver-binding':[],
        'direct-missing':[],
        'between-pages':[],
        'seed-missing':[],
    }.get(defect)
    if expected is not None:
        assert reports==expected


def test_reviewed_grid_fallback_helper_uses_independent_state():
    from types import SimpleNamespace

    calls = []
    capture = SimpleNamespace(
        l3b_api_first=True,
        _l3b_api_attempted=False,
        _l3b_api_progress_reported=False,
        _reviewed_grid_progress_reported=True,
        _corporate_last_progress_family='reviewed_grid',
        report_attachment_fallback=lambda: calls.append('l3b'),
        report_reviewed_grid_fallback=lambda: calls.append('reviewed'))

    driver._report_attachment_fallback(capture, True)
    assert calls == ['reviewed']


def test_reviewed_grid_fallback_helper_respects_cancellation():
    from types import SimpleNamespace

    calls = []
    capture = SimpleNamespace(
        l3b_api_first=True,
        _l3b_api_attempted=False,
        _l3b_api_progress_reported=False,
        _reviewed_grid_progress_reported=True,
        _corporate_last_progress_family='reviewed_grid',
        report_attachment_fallback=lambda: calls.append('l3b'),
        report_reviewed_grid_fallback=lambda: calls.append('reviewed'))

    def stop():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        driver._report_attachment_fallback(capture, True, check_cancel=stop)
    assert calls == []
