"""Scoped-only acquisition uses native originals, not relabelled diagnostics."""
from copy import deepcopy
import json

import pytest

from coretax_mpn import (
    LEGACY_SCOPED_ONLY_FORMAT, MpnSafetyError, MpnUnsupported, SCOPED_ONLY_MODE,
    SCOPED_POST_ORIGIN, mpn_custody, validate_mpn,
)
import coretax_mpn_period_probe as probe
from test_mpn import scope_run, payment_source
from test_mpn_capture_protocol import packet, snapshot
from test_mpn_period_probe import catalog
from support_isolated_browser import browser as browser


def parents():
    header,_=payment_source(amount='-1250.501')
    header.update(CurrencyCode='IDR',RevenueCode='411211',PaymentCode='100',
                  AccountingTypeCode='OtherTaxReturn',AccountingTypeDetailCode='DBP',
                  Reference='SYNTHETIC RAW REF',ReferenceNumber='SYNTHETIC REF',
                  ReferenceType='Payment',TransactionNumber='SYNTHETIC-PARENT-0007')
    rows=[header]
    for ordinal in range(1,53):
        row=deepcopy(header)
        row['RecordId']=f'00000000-0000-4000-8000-{100+ordinal:012d}'
        row['PeriodCode']=header['PeriodCode'] if ordinal==50 else '01012024'
        row['TransactionNumber']=f'SYNTHETIC-PARENT-{ordinal}'
        rows.append(row)
    return rows


@pytest.mark.parametrize('code',[None,'ambiguous','04042025',{'bad':True}])
def test_unknown_bootstrap_period_refuses(code):
    from test_mpn import TAXPAYER
    run=scope_run()
    run['mpn']={'taxpayer_id':TAXPAYER}
    rows=parents()[:2]
    rows[1]['PeriodCode']=code
    query={**snapshot([])['request'],'Rows':50}
    with pytest.raises(MpnUnsupported):
        probe.scoped_bootstrap_context(run,query,packet(rows,0,50),catalog())


@pytest.mark.parametrize('case',['false_empty','unknown','null','changed','extra_control_code'])
def test_positive_control_not_just_nonempty(case):
    from test_mpn import TAXPAYER
    run=scope_run()
    run['mpn']={'taxpayer_id':TAXPAYER}
    ctx=probe.scoped_bootstrap_context(run,{**snapshot([])['request'],'Rows':50},
                                 packet(parents()[:50],0,51),catalog())
    actual=dict(ctx['control_rows'])
    periods={key:'01012025' for key in actual}
    name='not-in-known-control'
    if case=='false_empty':
        actual.clear()
        periods.clear()
    elif case=='changed':
        actual[next(iter(actual))]='changed'
    elif case=='extra_control_code':
        periods[next(iter(periods))]='04042024'
    elif case=='unknown':
        name='not-in-known'
    else:
        name='is-null'
    with pytest.raises(MpnUnsupported):
        probe.validate_scoped_guard(name,ctx,actual,periods)


@pytest.mark.parametrize('proof_format', [LEGACY_SCOPED_ONLY_FORMAT, probe.SCOPED_ONLY_FORMAT])
def test_scoped_only_receipts_share_one_replay_budget(proof_format):
    proof = {
        'format': proof_format,
        'catalog_sha256': 'a' * 64,
        'source_pins': {'provider': 'b' * 64},
        'bootstrap': {'path': 'bootstrap.json', 'sha256': 'c' * 64, 'bytes': 1, 'request': {}},
        'guards': {name: [{'bytes': 1}] for name in probe.SCOPED_GUARDS},
    }
    proof['guards'][probe.SCOPED_GUARDS[0]][0]['bytes'] = probe.PROBE_BUDGET // 2
    proof['guards'][probe.SCOPED_GUARDS[1]][0]['bytes'] = probe.PROBE_BUDGET // 2 - 1
    probe.validate_scoped_only_proof(proof)
    proof['guards'][probe.SCOPED_GUARDS[2]][0]['bytes'] += 1
    with pytest.raises(MpnSafetyError, match='guard budget'):
        probe.validate_scoped_only_proof(proof)


def test_scoped_only_requires_explicit_direct_api(tmp_path):
    from coretax_mpn_browser import collect_mpn
    with pytest.raises(ValueError, match='scoped-only mode requires explicit direct API'):
        collect_mpn(object(), {}, tmp_path, scoped_only=True)


@pytest.fixture
def complete_direct_run(monkeypatch, tmp_path):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import (
        DEBIT_NONZERO_INVENTORY, DIRECT_LIST_FIRST_TRANSPORT,
    )
    from test_mpn_capture_protocol import SyntheticUI
    monkeypatch.setattr('coretax_mpn_browser.open_accounting_ui', SyntheticUI)
    # A zero-row SyntheticUI capture is an ordinary all-years COMPLETE run.
    run = scope_run()
    collect_mpn(object(), run, tmp_path)
    value = run['mpn']
    assert value['status'] == 'COMPLETE'
    assert value['inventory_scope'] == DEBIT_NONZERO_INVENTORY
    assert 'year_scope_proof' not in value
    value['capture_transport'] = DIRECT_LIST_FIRST_TRANSPORT
    return run


def test_scoped_complete_without_proof_is_refused(complete_direct_run):
    complete_direct_run['mpn']['year_scope_mode'] = SCOPED_ONLY_MODE
    with pytest.raises(MpnSafetyError, match='lacks its original proof'):
        validate_mpn(complete_direct_run)


@pytest.mark.parametrize('with_proof', [False, True])
def test_retired_guarded_scope_is_unsupported(complete_direct_run, with_proof):
    value = complete_direct_run['mpn']
    value['year_scope_mode'] = 'guarded-in-v1'
    if with_proof:
        # Reject the declaration before attempting to interpret the old proof.
        value['year_scope_proof'] = {'format': 'guarded-in-v1'}
    with pytest.raises(MpnSafetyError, match='year scope declaration is unsupported'):
        validate_mpn(complete_direct_run)


def test_cli_rejects_retired_year_scoped_flag(capsys):
    import coretax
    with pytest.raises(SystemExit) as exc:
        coretax.parser().parse_args(['--mpn-only', '--mpn-direct-api', '--mpn-year-scoped'])
    assert exc.value.code == 2
    assert 'unrecognized arguments: --mpn-year-scoped' in capsys.readouterr().err


def test_stop_after_scoped_bootstrap_validation_prevents_evidence_write(tmp_path, monkeypatch):
    from types import SimpleNamespace

    stopped = False

    def check_cancel():
        if stopped:
            raise KeyboardInterrupt

    def validate(*args, **kwargs):
        nonlocal stopped
        stopped = True
        return {}

    ui = SimpleNamespace(_stop=check_cancel, _freeze_catalog=lambda: None,
                         run={}, reference_raw=b'catalog',
                         list_snapshot={'request': {}, 'raw': b'bootstrap'})
    monkeypatch.setattr(probe, 'scoped_bootstrap_context', validate)
    with pytest.raises(KeyboardInterrupt):
        probe.prepare_scoped_only(ui, tmp_path, 1, None)
    assert not (tmp_path / 'scoped-only').exists()


def test_inverse_scope_covers_every_year_code_without_a_first_page_anchor():
    from test_mpn import TAXPAYER
    run=scope_run()
    run['mpn']={'taxpayer_id':TAXPAYER}
    query={**snapshot([])['request'],'Rows':50}
    original=packet(parents()[1:50],0,50)
    current=probe.scoped_bootstrap_context(run,query,original,catalog())
    assert current['allow_list_first_detail']
    assert set(current['plan']['codes']) <= set(current['controls'])
    legacy=probe.scoped_bootstrap_context(run,query,original,catalog(),proof_format=LEGACY_SCOPED_ONLY_FORMAT)
    assert not legacy['allow_list_first_detail']
    assert legacy['controls']==['01012024']


@pytest.mark.parametrize('case',['match','empty','false_empty','unknown','null','missing','missing_late',
                                'duplicate','foreign','late_anchor','late_blank_classification',
                                'late_unreviewed','missing_no_anchor', 'native_start_in_year',
                                'native_start_later', 'native_start_refused'])
def test_scoped_only_browser_and_held_publication(browser,tmp_path,monkeypatch,case):
    from coretax_mpn import DIRECT_POST_ORIGIN, mpn_list_first_detail_query
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn_export import export_mpn_workbook, read_mpn_proof, verify_mpn_workbook
    from test_mpn_capture_browser import portal
    from openpyxl import load_workbook
    rows=parents()
    blank_classification = case == 'late_blank_classification'
    native_start = case in ('native_start_in_year', 'native_start_later', 'native_start_refused')
    first_page_outside_year = case in (
        'empty', 'late_anchor', 'late_unreviewed', 'missing_no_anchor', 'native_start_later',
    ) or blank_classification
    completes = (case in ('match', 'empty', 'late_anchor', 'native_start_in_year', 'native_start_later')
                 or blank_classification)
    if first_page_outside_year:
        rows[0]['PeriodCode']='01012024'
        if case=='empty':
            rows[50]['PeriodCode']='01012024'
    root=tmp_path/'job'
    root.mkdir()
    requests=[]
    bootstrap_queries = []
    bootstrap_authorized = []
    references=json.loads(catalog())
    if first_page_outside_year:
        period=next(group for group in references['Payload'] if group['ReferenceDataType']=='PERIOD')
        detail_period=next(entry for entry in period['Details'] if entry['Code']=='01032025')
        detail_period['CodeDescription']='Januari - Maret 2025'
    with portal(browser,monkeypatch,direct_case='later_year_parent' if first_page_outside_year else 'success',
                reference_labels=True,
                delayed_page_size=True,size50=True,catalog_response=references,
                blank_detail_classification=blank_classification, native_bootstrap=native_start,
                request_language='id-ID' if native_start else 'en-US') as (page,metrics):
        monkeypatch.delenv('SPT_MPN_DIRECT_PAGE_SIZE',raising=False)
        if case=='late_unreviewed':
            from coretax_mpn_ui import CURRENT_SOURCE_PINS
            monkeypatch.setattr('coretax_mpn_ui.SOURCE_PINS',CURRENT_SOURCE_PINS)
            monkeypatch.setattr('coretax_mpn_ui.CURRENT_SOURCE_PINS',{'other-provider':'0'*64})
        def route(route):
            q=route.request.post_data_json
            rule=next((f for f in q['Filters'] if f['PropertyName']=='PeriodCode'),None)
            if rule is None:
                if (first_page_outside_year or native_start) and q['Rows'] == 50 and q['First'] == 0:
                    if native_start:
                        bootstrap_queries.append(q)
                        bootstrap_authorized.append(
                            route.request.all_headers().get('authorization') == 'Bearer SYNTHETIC_MPN_TOKEN')
                    if case == 'native_start_refused':
                        route.fulfill(body='{"IsSuccessful":false}', content_type='application/json')
                        return
                    route.fulfill(body=packet(rows[:50],0,51),content_type='application/json')
                else:
                    route.fallback()
                return
            assert q['Rows']==50
            requests.append((rule['MatchMode'],q['First']))
            if rule['MatchMode']=='in':
                data=[r for r in rows if r['PeriodCode'] in rule['Value']]
                if case=='missing':
                    data=data[1:]
                elif case in ('missing_late','missing_no_anchor'):
                    data=data[:-1]
                elif case=='duplicate':
                    data.append(data[-1])
                elif case=='foreign':
                    data=deepcopy(data)
                    data[-1]['TaxpayerTIN']='0000000000000999'
            elif rule['MatchMode']=='notIn':
                data=[r for r in rows if r['PeriodCode'] not in rule['Value']]
                if case=='false_empty':
                    data=[]
                elif case=='unknown' and len(rule['Value'])==5:
                    data=[{**rows[-1],'PeriodCode':'ambiguous'}]
            else:
                assert rule['MatchMode']=='isNull'
                data=[{**rows[-1],'PeriodCode':None}] if case=='null' else []
            first=q['First']
            part=data[first:first+50]
            # A rounded short/empty page and its independent aligned probe.
            total=(first+51 if len(part)==50 else first+50)
            route.fulfill(body=packet(part,first,total),content_type='application/json')
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run=scope_run()
        if case in ('duplicate','foreign'):
            with pytest.raises(MpnSafetyError):
                collect_mpn(page,run,root,direct_api=True,scoped_only=True)
        else:
            collect_mpn(page,run,root,direct_api=True,scoped_only=True)
        value=run['mpn']
        assert value['year_scope_mode'] == SCOPED_ONLY_MODE
        assert run['complete'] is completes, (value['audit'], metrics['detail'])
        assert all(q['First']==0 for q in metrics['list'] if not any(
            f['PropertyName']=='PeriodCode' for f in q['Filters']))
        if native_start:
            assert page.evaluate('searches') == 0
            assert page.locator('#IsDebitIsCredit .p-dropdown-label').inner_text() == 'Please select'
            assert bootstrap_authorized == [True]
            query, = bootstrap_queries
            assert query['LanguageId'] == 'id-ID'
            assert query['Filters'] == [
                {'PropertyName': 'IsCancelled', 'Value': '0', 'MatchMode': 'equals',
                 'CaseSensitive': True, 'AsString': False},
                {'PropertyName': 'Amount', 'Value': 0, 'MatchMode': 'notEquals'},
                {'PropertyName': 'TransactionType', 'Value': 'Debit', 'MatchMode': 'equals'},
            ]
        if completes:
            expected = {'match': 2, 'empty': 0, 'native_start_in_year': 2}.get(case, 1)
            assert value['headers']==len(value['rows'])==len(metrics['detail'])==expected
            assert all(b['origin']==SCOPED_POST_ORIGIN for b in value['bindings'] if b['kind']=='list')
            with mpn_custody(run,root):
                export_mpn_workbook(run,tmp_path/'scoped.xlsx')
            verify_mpn_workbook(run,tmp_path/'scoped.xlsx')
            if native_start:
                receipt = value['year_scope_proof']
                assert receipt['format'] == 'scoped-only-in-v3'
                assert receipt['bootstrap']['origin'] == 'scoped-bootstrap-post-v1'
                assert receipt['bootstrap']['request'] == query
                assert all(binding['origin'] == DIRECT_POST_ORIGIN for binding in value['bindings']
                           if binding['kind'] == 'detail')
                changed = deepcopy(run)
                changed['mpn']['year_scope_proof']['bootstrap']['request']['LanguageId'] = 'en-US'
                with pytest.raises(MpnSafetyError):
                    with mpn_custody(changed, root):
                        pytest.fail('Modified bootstrap entered held custody')
            if blank_classification:
                # The negative payment is exported with blank classifications.
                # Its positive top-up is still covered by the captured originals.
                assert value['coverage'] == {'excluded': 1, 'unresolved': 0, 'duplicates': 0}
                assert value['blank_detail_classification'] is True
                legacy = deepcopy(run)
                del legacy['mpn']['blank_detail_classification']
                with pytest.raises(MpnSafetyError, match='unqualified original detail'):
                    with mpn_custody(legacy, root):
                        pytest.fail('Unqualified rows entered held custody')
                row, = value['rows']
                assert row['amount'] == '-1250.501'
                assert (row['accounting_type'], row['accounting_detail']) == ('', '')
                workbook = load_workbook(tmp_path / 'scoped.xlsx', read_only=True)
                try:
                    assert workbook['MPN']['F5'].value is None
                    assert workbook['MPN']['G5'].value is None
                    assert workbook['MPN'].max_row == 5
                finally:
                    workbook.close()

                baseline = scope_run()
                baseline_root = tmp_path / 'all-years'
                baseline_root.mkdir()
                monkeypatch.setenv('SPT_MPN_DIRECT_PAGE_SIZE', '50')
                collect_mpn(page, baseline, baseline_root, direct_api=True)
                assert baseline['complete']
                assert baseline['mpn']['rows'] == value['rows']
                with mpn_custody(baseline, baseline_root):
                    export_mpn_workbook(baseline, tmp_path / 'baseline.xlsx')
                verify_mpn_workbook(baseline, tmp_path / 'baseline.xlsx')

            if case=='late_anchor':
                detail=next(b for b in value['bindings'] if b['kind']=='detail')
                parent=rows[50]['RecordId']
                assert detail['origin']==DIRECT_POST_ORIGIN
                assert detail['request']==mpn_list_first_detail_query(parent,detail['request']['LanguageId'])
                detail['request']['Rows']=25
                with pytest.raises(MpnSafetyError):
                    with mpn_custody(run,root):
                        pass
            if case=='match':
                assert value['year_scope_proof']['format'] == probe.SCOPED_ONLY_FORMAT
                assert SCOPED_ONLY_MODE != LEGACY_SCOPED_ONLY_FORMAT
                workbook = load_workbook(tmp_path / 'scoped.xlsx')
                try:
                    proof = read_mpn_proof(workbook)
                    assert proof['inventory_acquisition'] == SCOPED_ONLY_MODE
                    assert ('Cakupan induk dibaca', 'Tahun pajak pilihan (scoped-only)') in [
                        row[:2] for row in workbook['Audit'].values]
                    # Previously written physical workbook marker and checkpoint mode.
                    proof['inventory_acquisition'] = LEGACY_SCOPED_ONLY_FORMAT
                    workbook.properties.identifier = json.dumps(proof)
                    workbook.save(tmp_path / 'legacy-scoped.xlsx')
                    assert read_mpn_proof(workbook) == proof
                finally:
                    workbook.close()
                legacy_run = deepcopy(run)
                legacy_run['mpn']['year_scope_mode'] = LEGACY_SCOPED_ONLY_FORMAT
                with mpn_custody(legacy_run, root):
                    verify_mpn_workbook(legacy_run, tmp_path / 'legacy-scoped.xlsx')
                # A fresh ordinary all-years run with the same synthetic provider.
                base_root=tmp_path/'baseline'
                base_root.mkdir()
                baseline=scope_run()
                # Avoid the test route for an ordinary run; only non-filtered requests occur.
                monkeypatch.setenv('SPT_MPN_DIRECT_PAGE_SIZE', '50')
                collect_mpn(page,baseline,base_root,direct_api=True)
                assert baseline['complete']
                assert baseline['mpn']['rows']==value['rows']
                export_mpn_workbook(baseline,tmp_path/'baseline.xlsx')
                # Audit sheet intentionally counts fewer parent inventories.
                def cells(path):
                    w=load_workbook(path,read_only=True,data_only=True)
                    try:return list(w['MPN'].values)
                    finally:w.close()
                assert cells(tmp_path/'scoped.xlsx')==cells(tmp_path/'baseline.xlsx')
                proof=deepcopy(value['year_scope_proof'])
                value['year_scope_proof']['guards']['is-null'][0]['request']['Filters'][-1]['MatchMode']='equals'
                with pytest.raises(MpnSafetyError):
                    with mpn_custody(run,root):
                        pass
                value['year_scope_proof']=proof
                path=root/'mpn'/value['attempt']/'scoped-only'/'bootstrap.json'
                path.write_bytes(b'{}')
                with pytest.raises(MpnSafetyError):
                    with mpn_custody(run,root):
                        pass
        else:
            assert value['status']=='PARTIAL'
            assert not value['inventory_complete']
            if case == 'native_start_refused':
                assert not requests
                assert not metrics['detail']
                assert 'year_scope_proof' not in value
            if case in ('false_empty','unknown','null'):
                assert not any(mode=='in' for mode,_ in requests)
            if case in ('late_unreviewed','missing_no_anchor'):
                assert not metrics['detail']


@pytest.mark.parametrize('flags',[[],['--mpn-only'],
    ['--mpn-only','--mpn-direct-api','--mpn-all-years'],
    ['--mpn-only','--mpn-direct-api','--mpn-period-probe'],
    ['--mpn-only','--mpn-direct-api','--mpn-coverage-probe'],
    ['--mpn-direct-api','--mpn-all-years'],
    ['--mpn-direct-api','--spt-badan-only'],
    ['--mpn-direct-api','--inventory-only'],
    ['--mpn-direct-api','--from-json','unused']])
def test_cli_rejects_incompatible_scoped_only(monkeypatch,flags):
    import coretax
    def never(*args,**kwargs):
        pytest.fail('Invalid scope opened browser')
    monkeypatch.setattr(coretax,'sync_playwright',never)
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--mpn-scoped-only',*flags])
    assert exc.value.code==2

@pytest.mark.parametrize('count',[0,3,73])
def test_native_scoped_list_generator_rounded_and_empty(count):
    from types import SimpleNamespace
    from coretax_mpn import _source_digest, decode_mpn
    from test_mpn_pagination import source_rows
    from test_mpn import TAXPAYER
    run=scope_run()
    run['mpn']={'taxpayer_id':TAXPAYER}
    rows=source_rows(count)
    for r in rows:
        r['PeriodCode']='01012025'
    # Bootstrap an out-of-year parent for a positive control even in an empty year.
    other=parents()[1]
    other['RecordId']='00000000-0000-4000-8000-000000009999'
    context=probe.scoped_bootstrap_context(run,{**snapshot([])['request'],'Rows':50},
                                     packet([*rows[:min(count,49)],other],0,50 if count<49 else 51),catalog())
    context['selected_control']={r['RecordId']:_source_digest(r) for r in rows}
    requests=[]
    class UI:
        taxpayer=TAXPAYER
        def __init__(self):
            self.run=run
            self.list_snapshot={}
            self.observer=SimpleNamespace(latest={})
        def _stop(self):
            pass
        def _direct_page(self,kind,query,previous,*,scoped_inventory):
            assert kind=='list' and scoped_inventory
            first=query['First']
            requests.append(first)
            data=rows[first:first+50]
            total=first+51 if len(data)==50 else first+50
            raw=packet(data,first,total)
            result={'origin':SCOPED_POST_ORIGIN,'request':query,'first':first,'page_size':50,
                    'rows':decode_mpn(raw)['Payload']['Data'],'raw':raw,'total':total}
            self.observer.latest['list']=result
            return result
    pages=list(probe.scoped_inventory_pages(UI(),context,5))
    assert sum(len(p['rows']) for p in pages)==count
    assert requests==([0,50,100] if count==73 else [0,50])
    assert pages[-1]['terminal_role']=='empty-probe-v1'
