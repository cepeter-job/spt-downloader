"""Exact total and original null-Index continuation contracts; synthetic only."""
from copy import deepcopy
import json

import pytest

from coretax_mpn import decode_mpn, MpnSafetyError, mpn_custody
from test_mpn import scope_run, payment_source, DETAIL
from test_mpn_capture_protocol import SyntheticUI, snapshot


def payload(count, total, *, index=True):
    value = {'Data':[{} for _ in range(count)], 'TotalRecords':total}
    if index:
        value['Index'] = None
    return decode_mpn(json.dumps(value).encode())


@pytest.mark.parametrize('size', [10,25,50,100])
def test_frontier_total_requires_original_terminal_page(size):
    from coretax_mpn import validate_page_total, MPN_LIST_PAGE_SIZES
    previous = None
    for first,count,total in [(0,size,size+1),(size,size,2*size+1),(2*size,3,2*size+3)]:
        previous = validate_page_total(payload(count,total),first,size,previous,
                                       mode='frontier-v1',sizes=MPN_LIST_PAGE_SIZES)
    assert previous == 2*size+3


def test_rows100_is_list_only_and_keeps_detail_page_contract():
    from coretax_mpn import validate_page_total, MPN_LIST_PAGE_SIZES
    with pytest.raises(MpnSafetyError):
        validate_page_total(payload(100,101),0,100,mode='frontier-v1')
    assert validate_page_total(payload(100,101),0,100,mode='frontier-v1',
                               sizes=MPN_LIST_PAGE_SIZES) == 101


def test_accept_snapshot_refuses_detail_rows100():
    import coretax_mpn_browser as module
    parent='00000000-0000-4000-8000-000000000020'
    packet=snapshot(source_rows(1,parent=parent),kind='detail',parent=parent)
    packet['page_size']=100
    packet['request']['Rows']=100
    with pytest.raises(MpnSafetyError):
        module._accept_snapshot(packet,'detail',0)


def test_direct_bootstrap_query_requires_reviewed_rows_language_and_current_pins():
    from coretax_mpn import (CURRENT_SOURCE_PINS, mpn_direct_bootstrap_matches,
                             mpn_direct_bootstrap_query)
    taxpayer='00000000-0000-4000-8000-000000000001'
    query=mpn_direct_bootstrap_query(taxpayer)
    assert query['Rows']==100 and query['First']==0
    assert mpn_direct_bootstrap_matches(query,taxpayer,CURRENT_SOURCE_PINS)
    assert not mpn_direct_bootstrap_matches(query,taxpayer,{'other':'0'*64})
    for field,value in [('Rows',50),('First',100),('LanguageId','en-US')]:
        changed=deepcopy(query)
        changed[field]=value
        assert not mpn_direct_bootstrap_matches(changed,taxpayer,CURRENT_SOURCE_PINS)
    changed=deepcopy(query)
    changed['Filters'][0]['Value']='1'
    assert not mpn_direct_bootstrap_matches(changed,taxpayer,CURRENT_SOURCE_PINS)


def test_list_rows100_qualifies_page_local_50_and_99_and_bounds_provenance(
        monkeypatch, tmp_path):
    import coretax_mpn_browser as module
    from coretax_mpn import mpn_custody
    headers=source_rows(100)
    for index,header in enumerate(headers):
        header['PeriodCode']='01012025' if index in (50,99) else '01012024'
    children={}
    for index in (50,99):
        parent=headers[index]['RecordId']
        detail=source_rows(1,parent=parent)[0]
        detail['RecordId']=f'00000000-0000-4000-8000-{2000+index:012d}'
        detail['PeriodCode']='01012025'
        children[parent]=[detail]
    class UI(SyntheticUI):
        pass
    UI.children=children
    def list_pages(self,max_pages):
        packet=snapshot(headers,total=100)
        packet['request']['Rows']=packet['page_size']=100
        yield packet
    UI.list_pages=list_pages
    monkeypatch.setattr(module,'open_accounting_ui',UI)
    run=scope_run()
    module.collect_mpn(object(),run,tmp_path)
    assert run['complete'] and run['mpn']['status']=='COMPLETE'
    assert run['mpn']['headers']==100 and run['mpn']['details']==2
    assert len(run['mpn']['rows'])==2
    indices=sorted(occ['header_index'] for entry in run['mpn']['provenance']
                   for occ in entry['occurrences'])
    assert indices==[50,99]
    with mpn_custody(run,tmp_path):
        pass
    for field,value in [('header_index',100),('detail_index',50),
                        ('header_index',49),('detail_index',1)]:
        changed=deepcopy(run)
        changed['mpn']['provenance'][0]['occurrences'][0][field]=value
        with pytest.raises(MpnSafetyError):
            with mpn_custody(changed,tmp_path):
                pass
    changed=deepcopy(run)
    binding=next(item for item in changed['mpn']['bindings']
                 if item['kind']=='list' and item['request']['First']==0)
    binding['request']['Rows']=10
    from coretax_mpn import validate_mpn
    with pytest.raises(MpnSafetyError):
        validate_mpn(changed)


@pytest.mark.parametrize('first,count,total,previous,index', [
    (0,10,12,None,True), (0,10,11,None,False), (10,10,22,11,True),
    (10,10,21,12,True), (10,1,12,11,True), (10,0,10,11,True),
    (20,3,23,11,True)])
def test_frontier_refuses_arbitrary_totals_missing_index_and_gaps(first,count,total,previous,index):
    from coretax_mpn import validate_page_total
    with pytest.raises(MpnSafetyError):
        validate_page_total(payload(count,total,index=index),first,10,previous,mode='frontier-v1')


def test_legacy_fixed_total_still_refuses_change_and_unknown_mode():
    from coretax_mpn import validate_page_total
    for mode,total in [('fixed-v1',21),('unknown',11)]:
        with pytest.raises(MpnSafetyError):
            validate_page_total(payload(10,total),10,10,11,mode=mode)


def test_exact_eleven_rows_can_close_the_initial_frontier_without_rewriting_totals():
    from coretax_mpn import validate_page_total
    assert validate_page_total(payload(10,11),0,10,mode='frontier-v1') == 11
    assert validate_page_total(payload(1,11),10,10,11,mode='frontier-v1') == 11


def frontier_snapshot(rows,first,total):
    result = snapshot(rows,first=first,total=total)
    result['raw'] = result['raw'].replace(b'"Payload":{',b'"Payload":{"Index":null,',1)
    result['total_mode'] = 'frontier-v1'
    return result


@pytest.mark.parametrize('terminal', [True,False])
def test_collector_and_held_custody_require_a_complete_frontier(monkeypatch,tmp_path,terminal):
    import coretax_mpn_browser as module
    header,_ = payment_source()
    headers=[]
    for i in range(23):
        item=deepcopy(header)
        item['RecordId']=f'00000000-0000-4000-8000-{i+20:012d}'
        headers.append(item)
    class UI(SyntheticUI):
        children={h['RecordId']:[] for h in headers}
        def list_pages(self,max_pages):
            yield frontier_snapshot(headers[:10],0,11)
            yield frontier_snapshot(headers[10:20],10,21)
            if terminal:
                yield frontier_snapshot(headers[20:],20,23)
    monkeypatch.setattr(module,'open_accounting_ui',UI)
    run=scope_run()
    module.collect_mpn(object(),run,tmp_path)
    assert (run['mpn']['status']=='COMPLETE') is terminal
    assert run['mpn']['headers'] == (23 if terminal else 20)
    with mpn_custody(run,tmp_path):
        pass
    if terminal:
        run['mpn']['bindings'][0]['total_mode']='unknown'
        with pytest.raises(MpnSafetyError):
            with mpn_custody(run,tmp_path):
                pass


def source_rows(count, *, parent=None):
    header,detail=payment_source()
    values=[]
    for index in range(count):
        row=deepcopy(detail if parent else header)
        row['RecordId']=f'00000000-0000-4000-8000-{index+(1000 if parent else 100):012d}'
        if parent:
            row['HeaderRecordId']=parent
        values.append(row)
    return values


def owned_pages(ui,packets,*,kind='list',parent=None,cap=100,terminal_next=False,slow_next=False,fail_next=False):
    """Drive actual observer requests/responses and actual AccountingUI._pages."""
    from test_mpn_browser import Request,Response
    if parent:
        ui.observer.begin_detail(parent)
    def respond(packet):
        request=Request(ui.page,kind=kind,**({'parent':parent} if parent else {}))
        body=json.loads(request.post_data)
        body['First']=packet['first']
        request.post_data=json.dumps(body)
        ui.observer.on_request(request)
        response=Response(request)
        response._body=packet['raw']
        ui.observer.on_response(response)
        return ui.observer.latest[kind]
    class Owner:
        index=0
        clicks=0
        def locator(self,selector):
            assert selector=='.p-paginator-next:not([disabled]):not(.p-disabled)'
            return self
        def count(self):
            return int(self.index+1<len(packets) or terminal_next)
        def is_visible(self):
            return True
        def click(self,*,timeout):
            self.clicks+=1
            if fail_next or (slow_next and timeout <= 1000):
                from playwright.sync_api import TimeoutError
                raise TimeoutError('Synthetic slow Next')
            self.index+=1
            respond(packets[self.index])
    owner=Owner()
    if fail_next:
        from playwright.sync_api import TimeoutError
        with pytest.raises(TimeoutError, match='Synthetic slow Next'):
            list(ui._pages(kind,owner,respond(packets[0]),cap))
        return [],owner
    return list(ui._pages(kind,owner,respond(packets[0]),cap)),owner


def test_actual_pages_derives_frontier_and_owns_paginator_until_terminal(tmp_path,monkeypatch):
    from test_mpn_source_custody import source_ui
    ui,_,_=source_ui(tmp_path,monkeypatch)
    rows=source_rows(23)
    packets=[frontier_snapshot(rows[:10],0,11),frontier_snapshot(rows[10:20],10,21),frontier_snapshot(rows[20:],20,23)]
    for packet in packets:
        packet.pop('total_mode')  # The production UI must derive it from original bytes.
    pages,owner=owned_pages(ui,packets)
    assert [page['total'] for page in pages]==[11,21,23]
    assert [page['total_mode'] for page in pages]==['frontier-v1']*3
    assert owner.clicks==2
    ui.observer.close()


@pytest.mark.parametrize('fail_next', [False, True])
def test_parent_next_waits_without_replaying_click(tmp_path, monkeypatch, fail_next):
    from test_mpn_source_custody import source_ui
    ui, _, _ = source_ui(tmp_path, monkeypatch)
    rows = source_rows(11)
    packets = [frontier_snapshot(rows[:10], 0, 11), frontier_snapshot(rows[10:], 10, 11)]
    pages, owner = owned_pages(ui, packets, slow_next=True, fail_next=fail_next)
    assert [page['first'] for page in pages] == ([] if fail_next else [0, 10])
    assert owner.clicks == 1
    assert ui.observer._action is None
    ui.observer.close()


def test_actual_detail_pages_choose_modes_independently_for_each_parent(tmp_path,monkeypatch):
    from test_mpn_source_custody import source_ui
    ui,_,_=source_ui(tmp_path,monkeypatch)
    parents=['00000000-0000-4000-8000-000000000020','00000000-0000-4000-8000-000000000021']
    fixed=snapshot(source_rows(2,parent=parents[0]),kind='detail',parent=parents[0])
    pages,_=owned_pages(ui,[fixed],kind='detail',parent=parents[0])
    assert [page['total_mode'] for page in pages]==['fixed-v1']
    rows=source_rows(12,parent=parents[1])
    packets=[snapshot(rows[:10],kind='detail',parent=parents[1],total=11),
             snapshot(rows[10:],kind='detail',parent=parents[1],first=10,total=12)]
    for packet in packets:
        packet['raw']=packet['raw'].replace(b'"Payload":{',b'"Payload":{"Index":null,',1)
    pages,owner=owned_pages(ui,packets,kind='detail',parent=parents[1])
    assert [page['total_mode'] for page in pages]==['frontier-v1']*2 and owner.clicks==1
    ui.observer.close()


@pytest.mark.parametrize('cap,terminal_next',[(1,False),(100,True)])
def test_actual_pages_refuse_cap_or_enabled_next_after_terminal(tmp_path,monkeypatch,cap,terminal_next):
    from test_mpn_source_custody import source_ui
    from coretax_mpn import MpnUnsupported
    ui,_,_=source_ui(tmp_path,monkeypatch)
    rows=source_rows(11)
    packets=[frontier_snapshot(rows[:10],0,11),frontier_snapshot(rows[10:],10,11)]
    with pytest.raises(MpnSafetyError if terminal_next else MpnUnsupported):
        owned_pages(ui,packets,cap=cap,terminal_next=terminal_next)
    ui.observer.close()


@pytest.mark.parametrize('explicit,held', [(True, True), (False, False)])
def test_held_list_query_equates_explicit_filter_defaults(monkeypatch,tmp_path,explicit,held):
    import coretax_mpn_browser as module
    headers=source_rows(11)
    class UI(SyntheticUI):
        children={h['RecordId']:[] for h in headers}
        def list_pages(self,max_pages):
            yield frontier_snapshot(headers[:10],0,11)
            second=frontier_snapshot(headers[10:],10,11)
            second['request']['Filters'][0].update(
                {'CaseSensitive': explicit, 'AsString': False})
            yield second
    monkeypatch.setattr(module,'open_accounting_ui',UI)
    run=scope_run()
    if held:
        module.collect_mpn(object(),run,tmp_path)
        assert run['mpn']['status']=='COMPLETE'
        with mpn_custody(run,tmp_path):
            pass
    else:
        with pytest.raises(MpnSafetyError):
            module.collect_mpn(object(),run,tmp_path)
        assert run['mpn']['status']=='PARTIAL'


def test_out_of_year_headers_skip_detail_capture_with_custody_proof(monkeypatch,tmp_path):
    import coretax_mpn_browser as module
    header,detail=payment_source()
    in_scope=[deepcopy(header), deepcopy(header)]
    in_scope[0]['RecordId']='00000000-0000-4000-8000-000000000020'
    in_scope[1]['RecordId']='00000000-0000-4000-8000-000000000021'
    out_scope=deepcopy(header)
    out_scope['RecordId']='00000000-0000-4000-8000-000000000022'
    out_scope['PeriodCode']='01012024'
    malformed=deepcopy(header)
    malformed['RecordId']='00000000-0000-4000-8000-000000000023'
    malformed['PeriodCode']='not-a-period'
    headers=[*in_scope, out_scope, malformed]
    in_details={h['RecordId']:[] for h in in_scope}
    detail = deepcopy(detail)
    detail['HeaderRecordId'] = in_scope[0]['RecordId']
    in_details[in_scope[0]['RecordId']]=[detail]
    malformed_detail=deepcopy(detail)
    malformed_detail['RecordId']='00000000-0000-4000-8000-000000000024'
    malformed_detail['HeaderRecordId']=malformed['RecordId']
    in_details[malformed['RecordId']]=[malformed_detail]
    opened=[]
    class UI(SyntheticUI):
        def list_pages(self,max_pages):
            yield snapshot(headers)
        def detail_pages(self,header,max_pages):
            opened.append(header['RecordId'])
            yield snapshot(in_details[header['RecordId']],kind='detail',
                           parent=header['RecordId']),None
    monkeypatch.setattr(module,'open_accounting_ui',UI)
    run=scope_run()
    module.collect_mpn(object(),run,tmp_path)
    assert opened==[h['RecordId'] for h in in_scope]+[malformed['RecordId']]
    assert run['mpn']['headers']==4 and run['mpn']['details']==2
    assert [row['record_id'] for row in run['mpn']['rows']]==[DETAIL]
    # Malformed header code cannot prove out-of-scope: its (unresolved)
    # detail audit keeps the run PARTIAL, but custody still reconciles.
    assert run['mpn']['status']=='PARTIAL'
    with mpn_custody(run,tmp_path):
        pass


def test_out_of_year_skip_cannot_hide_missing_in_scope_details(monkeypatch,tmp_path):
    import coretax_mpn_browser as module
    header,detail=payment_source()
    out_scope=deepcopy(header)
    out_scope['RecordId']='00000000-0000-4000-8000-000000000022'
    out_scope['PeriodCode']='01012024'
    headers=[deepcopy(header), out_scope]
    class UI(SyntheticUI):
        children={headers[0]['RecordId']:[detail]}
        def list_pages(self,max_pages):
            yield snapshot(headers)
    monkeypatch.setattr(module,'open_accounting_ui',UI)
    run=scope_run()
    module.collect_mpn(object(),run,tmp_path)
    assert run['mpn']['status']=='COMPLETE'
    with mpn_custody(run,tmp_path):
        pass
    run['mpn']['bindings']=[b for b in run['mpn']['bindings']
                            if not (b['kind']=='detail'
                                    and b['parent_id']==headers[0]['RecordId'])]
    with pytest.raises(MpnSafetyError):
        with mpn_custody(run,tmp_path):
            pass


@pytest.mark.parametrize('terminal',[True,False])
def test_held_detail_frontier_is_independent_and_cannot_omit_terminal(monkeypatch,tmp_path,terminal):
    import coretax_mpn_browser as module
    headers=source_rows(2)
    parent=headers[1]['RecordId']
    details=source_rows(12,parent=parent)
    class UI(SyntheticUI):
        def list_pages(self,max_pages):
            yield snapshot(headers)
        def detail_pages(self,header,max_pages):
            if header['RecordId']!=parent:
                yield snapshot([],kind='detail',parent=header['RecordId']),None
                return
            for first,total,rows in [(0,11,details[:10])]+([(10,12,details[10:])] if terminal else []):
                packet=snapshot(rows,kind='detail',parent=parent,first=first,total=total)
                packet['raw']=packet['raw'].replace(b'"Payload":{',b'"Payload":{"Index":null,',1)
                packet['total_mode']='frontier-v1'
                yield packet,None
    monkeypatch.setattr(module,'open_accounting_ui',UI)
    run=scope_run()
    module.collect_mpn(object(),run,tmp_path)
    assert (run['mpn']['status']=='COMPLETE') is terminal
    with mpn_custody(run,tmp_path):
        pass
    if terminal:
        binding=[b for b in run['mpn']['bindings'] if b['kind']=='detail' and b['parent_id']==parent][-1]
        original=deepcopy(binding)
        for field,value in [('total_mode','fixed-v1'),('request',{**binding['request'],'Rows':25}),
                            ('request',{**binding['request'],'SortOrder':1})]:
            binding.clear();binding.update(deepcopy(original));binding[field]=value
            with pytest.raises(MpnSafetyError):
                with mpn_custody(run,tmp_path):
                    pass


@pytest.mark.parametrize('terminal', [True, False])
def test_held_frontier_reordered_reviewed_filters_preserve_original_request(monkeypatch, tmp_path, terminal):
    import coretax_mpn_browser as module
    from test_mpn_paginator_refused import reviewed_query, reordered_query
    headers = source_rows(23)
    class UI(SyntheticUI):
        children = {h['RecordId']: [] for h in headers}
        def list_pages(self, max_pages):
            for index, (first, total, rows) in enumerate(
                    [(0, 11, headers[:10]), (10, 21, headers[10:20])]
                    + ([(20, 23, headers[20:])] if terminal else [])):
                page = frontier_snapshot(rows, first, total)
                (reviewed_query if index == 0 else reordered_query)(page['request'])
                yield page
    monkeypatch.setattr(module, 'open_accounting_ui', UI)
    run = scope_run()
    module.collect_mpn(object(), run, tmp_path)
    assert (run['mpn']['status'] == 'COMPLETE') is terminal
    bindings = [b for b in run['mpn']['bindings'] if b['kind'] == 'list']
    assert bindings[0]['request']['Filters'][0]['PropertyName'] == 'Amount'
    assert bindings[1]['request']['Filters'][0]['PropertyName'] == 'IsCancelled'
    with mpn_custody(run, tmp_path):
        pass
    bindings[1]['request']['Filters'][0]['Value'] = 0
    with pytest.raises(MpnSafetyError):
        with mpn_custody(run, tmp_path):
            pass

@pytest.mark.parametrize('case', ['complete', 'missing_probe', 'duplicate', 'gap',
                                  'nonempty_probe', 'bad_total', 'wrong_query', 'bad_index'])
def test_rounded_903_terminal_capture_and_held_replay(monkeypatch, tmp_path, case):
    import coretax_mpn_browser as module
    from coretax_mpn import TERMINAL_PROBE_ORIGIN
    headers = source_rows(903)
    for header in headers:
        header['PeriodCode'] = '01012024'
    class UI(SyntheticUI):
        def list_pages(self, max_pages):
            for first in range(0, 900, 10):
                yield frontier_snapshot(headers[first:first+10], first, first+11)
            tail = deepcopy(headers[900:])
            if case == 'duplicate':
                tail[0] = deepcopy(headers[0])
            page = frontier_snapshot(tail, 890 if case == 'gap' else 900, 910)
            page['terminal_role'] = 'rounded-tail-v1'
            yield page
            if case == 'missing_probe':
                return
            probe = frontier_snapshot([headers[0]] if case == 'nonempty_probe' else [],
                                      910, 921 if case == 'bad_total' else 910)
            probe.update(origin=TERMINAL_PROBE_ORIGIN, terminal_role='empty-probe-v1')
            if case == 'wrong_query':
                probe['request']['Filters'].reverse()
            if case == 'bad_index':
                probe['raw'] = probe['raw'].replace(b'"Index":null,', b'')
            yield probe
    monkeypatch.setattr(module, 'open_accounting_ui', UI)
    run = scope_run()
    if case not in ('complete', 'missing_probe'):
        with pytest.raises(MpnSafetyError):
            module.collect_mpn(object(), run, tmp_path)
        assert run['mpn']['status'] == 'PARTIAL'
        return
    module.collect_mpn(object(), run, tmp_path)
    value = run['mpn']
    assert value['headers'] == 903
    assert (value['status'] == 'COMPLETE') is (case == 'complete')
    with mpn_custody(run, tmp_path):
        pass
    bindings = value['bindings']
    tail = next(b for b in bindings if b.get('terminal_role') == 'rounded-tail-v1')
    assert decode_mpn((tmp_path / tail['path']).read_bytes())['Payload']['TotalRecords'] == '910'
    if case == 'complete':
        probe = bindings[-1]
        assert probe['origin'] == TERMINAL_PROBE_ORIGIN and probe['request']['First'] == 910
        assert len(value['evidence']) == 92
        # Missing probe cannot certify completeness even with matching data counters.
        original = deepcopy(value)
        value['bindings'].pop()
        value['evidence'].pop()
        with pytest.raises(MpnSafetyError):
            with mpn_custody(run, tmp_path):
                pass
        run['mpn'] = original
        run['mpn']['bindings'][-1]['request']['Filters'][1]['Value'] = False
        with pytest.raises(MpnSafetyError):
            with mpn_custody(run, tmp_path):
                pass
        run['mpn']['bindings'][-1]['request']['Filters'][1]['Value'] = 0
        run['mpn']['bindings'][-1]['request']['First'] = 920
        with pytest.raises(MpnSafetyError):
            with mpn_custody(run, tmp_path):
                pass


@pytest.mark.parametrize('total', [0, 903, 910, 920])
def test_empty_probe_keeps_bounded_literal_total(total):
    from coretax_mpn import rounded_terminal_total, validate_terminal_probe
    assert rounded_terminal_total(payload(3, 910), 900, 10, 901) == 910
    validate_terminal_probe(payload(0, total), 910, 10, 903)


@pytest.mark.parametrize('count,total,first,previous', [
    (3, 910, 900, 900), (3, 910, 890, 891), (3, 911, 900, 901),
    (0, 910, 900, 901), (10, 910, 900, 901)])
def test_rounded_terminal_requires_exact_preceding_frontier(count, total, first, previous):
    from coretax_mpn import rounded_terminal_total
    with pytest.raises(MpnSafetyError):
        rounded_terminal_total(payload(count, total), first, 10, previous)

@pytest.mark.parametrize('size', [10, 25, 50, 100])
@pytest.mark.parametrize('count_kind', ['empty', 'short', 'multi'])
def test_generalized_rounded_list_and_held_probe(monkeypatch, tmp_path, size, count_kind):
    import coretax_mpn_browser as module
    from coretax_mpn import TERMINAL_PROBE_ORIGIN
    count = {'empty': 0, 'short': 3, 'multi': 2*size+3}[count_kind]
    headers = source_rows(count)
    for header in headers:
        header['PeriodCode'] = '01012024'
    def page(rows, first, total):
        packet = frontier_snapshot(rows, first, total)
        packet['request']['Rows'] = packet['page_size'] = size
        return packet
    class UI(SyntheticUI):
        def list_pages(self, max_pages):
            first = 0
            while count-first >= size:
                yield page(headers[first:first+size], first, first+size+1)
                first += size
            tail = page(headers[first:], first, first+size)
            tail['terminal_role'] = 'rounded-tail-v1'
            yield tail
            probe = page([], first+size, first+2*size)
            probe.update(origin=TERMINAL_PROBE_ORIGIN, terminal_role='empty-probe-v1')
            yield probe
    monkeypatch.setattr(module, 'open_accounting_ui', UI)
    run = scope_run()
    module.collect_mpn(object(), run, tmp_path)
    assert run['complete'] and run['mpn']['headers'] == count
    with mpn_custody(run, tmp_path):
        pass
    run['mpn']['inventory_complete'] = False
    run['mpn']['bindings'].pop()
    run['mpn']['evidence'].pop()
    with pytest.raises((MpnSafetyError, ValueError)):
        with mpn_custody(run, tmp_path):
            pass


@pytest.mark.parametrize('size', [10, 25, 50, 100])
def test_first_rounded_candidate_requires_probe_and_rejects_wrong_size(size):
    from coretax_mpn import rounded_terminal_total, validate_terminal_probe
    assert rounded_terminal_total(payload(0, size), 0, size, None) == size
    assert rounded_terminal_total(payload(3, size), 0, size, None) == size
    validate_terminal_probe(payload(0, 2*size), size, size, 0)
    with pytest.raises(MpnSafetyError):
        rounded_terminal_total(payload(3, size), 0, size, 1)
    with pytest.raises(MpnSafetyError):
        validate_terminal_probe(payload(0, 2*size), size, size, size)
