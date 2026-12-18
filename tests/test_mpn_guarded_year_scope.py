"""Guarded native IN proof tests; synthetic taxpayers only."""
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path

import pytest

import coretax_mpn_period_probe as period_probe
from coretax_mpn import MpnSafetyError, MpnUnsupported, decode_mpn, mpn_custody, period_code_year
from spt_desktop.output_windows import DirectoryGuard
from test_mpn import scope_run, TAXPAYER
from test_mpn_capture_protocol import snapshot
from test_mpn_pagination import source_rows
from test_mpn_period_probe import catalog
from support_isolated_browser import browser as browser


def packet(rows, first, total):
    return snapshot(rows, first=first, total=total)['raw'].replace(
        b'"Payload":{', b'"Payload":{"Index":null,', 1)


def fixture(root, count, case):
    run = scope_run()
    rows = source_rows(count)
    for row in rows:
        row['PeriodCode'] = '01012025'
    if case == 'unknown':
        rows[0]['PeriodCode'] = None
    if case == 'unlisted':
        rows[0]['PeriodCode'] = '04042025'
    original = catalog()
    request = snapshot([])['request']
    run['mpn'] = {'attempt': 'a'*32, 'taxpayer_id': TAXPAYER, 'headers': len(rows),
                  'source_pins': {'synthetic-main':'synthetic-digest'},
                  'bindings': [{'kind': 'catalog', 'path': 'catalog'},
                               {'kind': 'list', 'path': 'all-years', 'request': request}]}
    readers = [({'path':'catalog'},io.BytesIO(original)),
               ({'path':'all-years'},io.BytesIO(packet(rows,0,len(rows))))]
    initial = {**deepcopy(request), 'Rows':50}
    plan = period_probe.period_plan(original, run['year'])
    initial['Filters'].append(period_probe.alternative_rule('in',plan['codes'],run['year']))
    directory = root/'mpn'/run['mpn']['attempt']/'year-scope'
    directory.mkdir(parents=True)
    selected = [row for row in rows if row['PeriodCode'] in plan['codes']]
    if case == 'missing':
        selected.pop()
    if case == 'duplicate':
        selected[-1] = selected[0]
    if case == 'foreign':
        selected[-1]['TaxpayerTIN']='0000000000000999'
    if case == 'changed':
        selected[-1]['TransactionNumber']='changed'
    parts = []
    if len(selected) >= 50:
        parts.append((0,51,selected[:50],'continue'))
        parts.append((50,100,selected[50:],'rounded'))
        parts.append((100,150,[],'empty-probe'))
    else:
        parts.append((0,50,selected,'rounded'))
        parts.append((50,100,[],'empty-probe'))
    if case == 'no_probe':
        parts.pop()
    if case == 'nonempty_probe':
        parts[-1]=(parts[-1][0],parts[-1][1],rows[:1],'empty-probe')
    pages = []
    for index,(first,total,part,state) in enumerate(parts,1):
        raw=packet(part,first,total)
        name=f'{index:06d}.json'
        (directory/name).write_bytes(raw)
        pages.append({'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),
                      'request':{**deepcopy(initial),'First':first},'state':state,
                      'actual_rows':len(part),'literal_total':total})
    if case == 'gap':
        pages[-1]['request']['First']+=50
    if case == 'changed_filter':
        pages[0]['request']['Filters'][-1]['Value'].pop()
    if case == 'typed_filter':
        pages[0]['request']['Filters'][1]['Value']=False
    if case == 'tamper':
        (directory/pages[-1]['path']).write_bytes(b'{}')
    proof={'format':'guarded-in-v1','catalog_sha256':hashlib.sha256(original).hexdigest(),
           'parents':count,'pages':pages,'source_pins':deepcopy(run['mpn']['source_pins'])}
    if case == 'catalog_drift':
        proof['catalog_sha256']='b'*64
    if case == 'pins':
        proof['source_pins']={'synthetic-main':'changed'}
    run['mpn']['year_scope_proof']=proof
    return run,readers


@pytest.mark.parametrize('count',[0,3,73])
def test_held_scope_reconciles_short_empty_and_73(tmp_path,count):
    run,readers=fixture(tmp_path,count,'valid')
    with ExitStack() as stack, DirectoryGuard() as guard:
        held=period_probe.hold_year_scope_proof(run,tmp_path,readers,stack,guard)
        assert len(held)==(3 if count==73 else 2)


@pytest.mark.parametrize('case',['unknown','unlisted','missing','duplicate','foreign','changed','no_probe',
                                 'nonempty_probe','gap','changed_filter','typed_filter','tamper','catalog_drift','pins'])
def test_scope_proof_refuses_incomplete_or_contradictory_originals(tmp_path,case):
    run,readers=fixture(tmp_path,73,case)
    with ExitStack() as stack, DirectoryGuard() as guard:
        with pytest.raises((MpnSafetyError,MpnUnsupported)):
            period_probe.hold_year_scope_proof(run,tmp_path,readers,stack,guard)


def test_scope_proof_rejects_path_escape(tmp_path):
    run,_=fixture(tmp_path,3,'valid')
    run['mpn']['year_scope_proof']['pages'][0]['path']='../outside.json'
    with pytest.raises(MpnSafetyError):
        period_probe.validate_year_scope_proof(run['mpn']['year_scope_proof'])


@pytest.mark.parametrize('case', ['match', 'missing', 'catalog_drift', 'scope_mkdir', 'scope_write'])
def test_guarded_production_capture_keeps_workbook_and_refuses_bad_scope(browser,tmp_path,monkeypatch,case):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn_export import export_mpn_workbook
    from test_mpn_capture_browser import portal
    from openpyxl import load_workbook
    root=tmp_path/'job'
    root.mkdir()
    scoped_queries=[]
    with portal(browser,monkeypatch,direct_case='success',reference_labels=True,catalog_response=json.loads(catalog())) as (page,metrics):
        def route(route):
            q=route.request.post_data_json
            rule=next((f for f in q['Filters'] if f['PropertyName']=='PeriodCode'),None)
            if rule is None:
                route.fallback()
                return
            assert rule['MatchMode']=='in' and q['Rows']==50
            scoped_queries.append(q['First'])
            parents=[]
            for file in sorted((root/'mpn').glob('*/*-list.json')):
                for row in decode_mpn(file.read_bytes())['Payload']['Data']:
                    if period_code_year(row.get('PeriodCode'))==2025:
                        parents.append(row)
            if case=='missing':
                parents.pop()
            first=q['First']
            raw=packet(parents if first==0 else [],first,first+50)
            route.fulfill(body=raw,content_type='application/json')
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        if case=='catalog_drift':
            original=period_probe.scan
            def drift(*args,**kwargs):
                kwargs['catalog_sha256']='b'*64
                return original(*args,**kwargs)
            monkeypatch.setattr(period_probe,'scan',drift)
        if case == 'scope_mkdir':
            mkdir = Path.mkdir

            def deny_scope_dir(path, *args, **kwargs):
                if path.name == 'year-scope':
                    raise PermissionError('private-path-placeholder')
                return mkdir(path, *args, **kwargs)

            monkeypatch.setattr(Path, 'mkdir', deny_scope_dir)
        elif case == 'scope_write':
            open_file = Path.open

            def deny_scope_original(path, *args, **kwargs):
                if path.parent.name == 'year-scope' and path.name == '000001.json':
                    raise OSError('private-path-placeholder')
                return open_file(path, *args, **kwargs)

            monkeypatch.setattr(Path, 'open', deny_scope_original)
        run=scope_run()
        if case=='catalog_drift':
            with pytest.raises(MpnSafetyError):
                collect_mpn(page,run,root,direct_api=True,year_scoped=True)
        else:
            collect_mpn(page,run,root,direct_api=True,year_scoped=True)
        value=run['mpn']
        assert value['year_scope_mode']=='guarded-in-v1'
        assert run['complete'] is (case=='match')
        assert ('year_scope_proof' in value) is (case=='match')
        if case=='match':
            assert scoped_queries==[0,50]
            assert value['year_scope_proof']['parents']==2
            with mpn_custody(run,root):
                export_mpn_workbook(run,tmp_path/'scoped.xlsx')
            baseline=deepcopy(run)
            baseline['mpn'].pop('year_scope_proof')
            baseline['mpn'].pop('year_scope_mode')
            with mpn_custody(baseline,root):
                export_mpn_workbook(baseline,tmp_path/'baseline.xlsx')
            def workbook(path):
                wb=load_workbook(path,read_only=True,data_only=True)
                try:
                    return [(sheet.title,list(sheet.values)) for sheet in wb]
                finally:
                    wb.close()
            assert workbook(tmp_path/'baseline.xlsx')==workbook(tmp_path/'scoped.xlsx')
            value.pop('year_scope_proof')
            with pytest.raises(MpnSafetyError):
                with mpn_custody(run,root):
                    pass
        else:
            assert value['status']=='PARTIAL'
            assert not value['inventory_complete']
            assert len(value['rows'])==2
            expected_offsets = {'missing': [0, 50], 'scope_write': [0]}
            assert scoped_queries == expected_offsets.get(case, [])
            if case in {'scope_mkdir', 'scope_write'}:
                assert value['evidence']
                assert 'private-path-placeholder' not in json.dumps(value['audit'])
                with mpn_custody(run, root):
                    pass


@pytest.mark.parametrize('flags',[[],['--mpn-only'],['--mpn-direct-api'],
                                    ['--mpn-only','--mpn-direct-api','--mpn-period-probe'],
                                    ['--mpn-only','--mpn-direct-api','--mpn-all-years']])
def test_guarded_mode_cli_rejects_invalid_scope_before_browser(monkeypatch,flags):
    import coretax
    def never(*args,**kwargs):
        pytest.fail('Invalid scope opened browser')
    monkeypatch.setattr(coretax,'sync_playwright',never)
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--mpn-year-scoped',*flags])
    assert exc.value.code==2
