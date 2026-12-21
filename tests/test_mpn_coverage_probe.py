"""Coverage experiments must never certify an unproved production inventory."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import io
import json

import pytest

from coretax_mpn import MpnSafetyError, MpnUnsupported, decode_mpn
import coretax_mpn_period_probe as probe
from test_mpn import scope_run, TAXPAYER
from test_mpn_capture_protocol import snapshot
from test_mpn_guarded_year_scope import packet
from test_mpn_pagination import source_rows
from test_mpn_period_probe import catalog
from support_isolated_browser import browser as browser


def witness(codes):
    run = scope_run()
    rows = source_rows(len(codes))
    for row, code in zip(rows, codes):
        row['PeriodCode'] = code
    run['mpn'] = {'taxpayer_id': TAXPAYER, 'headers':len(rows),
                  'bindings':[{'kind':'catalog','path':'catalog'},
                              {'kind':'list','path':'all-years','request':snapshot([])['request']}]}
    readers = [({'path':'catalog'},io.BytesIO(catalog())),
               ({'path':'all-years'},io.BytesIO(packet(rows,0,len(rows))))]
    return run, rows, readers


def test_partition_preserves_unknown_and_catalog_malformed_values():
    codes = ['01012025','01012024','ambiguous','04042025',None,{'malformed':True}]
    run, rows, readers = witness(codes)
    p = probe.coverage_partition(run,readers)
    ids = [row['RecordId'] for row in rows]
    assert set(p['known']) == {'01012025','02022025','01032025','01122025','01012024'}
    assert p['control'] == ['01012025','01012024']
    assert set(p['unknown']) == {ids[2],ids[3],ids[5]}
    assert set(p['nulls']) == {ids[4]}
    assert p['uncovered'] == 4
    cases = {name:(rule,expected) for name,rule,expected in probe.coverage_cases(p)}
    assert set(cases['not-in-year'][1]) == {ids[1],ids[2],ids[3],ids[5]}
    assert set(cases['not-in-known-control'][1]) == {ids[0],ids[1],ids[2],ids[3],ids[5]}
    assert cases['is-null'][0]['Value'] is None
    assert cases['not-in-known'][0]['MatchMode'] == 'notIn'
    assert 'ambiguous' not in cases['not-in-known'][0]['Value']


def test_coverage_partition_missing_period_is_unsupported(monkeypatch):
    run, _, readers = witness(['01012025'])
    monkeypatch.setattr(probe, 'held_scope_inventory',
                        lambda *args: ({}, {}, {}, 0, {}, 'synthetic'))
    monkeypatch.setattr(probe, 'captured_catalogs', lambda *args, **kwargs: ({}, {}))
    with pytest.raises(MpnUnsupported, match='catalog inventory'):
        probe.coverage_partition(run, readers)


@pytest.mark.parametrize('stop_at', ['entry', 'after_custody', 'after_scan'])
def test_coverage_stop_prevents_unstarted_writes(tmp_path, monkeypatch, stop_at):
    import coretax_mpn_ui

    run, _, readers = witness(['01012025'])
    run['mpn'].update(status='COMPLETE', source_pins={})
    stopped = stop_at == 'entry'
    summaries = []

    def check_cancel():
        if stopped:
            raise KeyboardInterrupt

    @contextmanager
    def custody(current, folder, *, check_cancel):
        nonlocal stopped
        yield readers
        stopped = stop_at == 'after_custody'

    @contextmanager
    def ui(page, candidate, folder, *, check_cancel):
        yield object()

    def scan(*args, **options):
        nonlocal stopped
        assert options['check_cancel'] is check_cancel
        stopped = True
        return {}

    monkeypatch.setattr(probe, 'mpn_custody', custody)
    monkeypatch.setattr(coretax_mpn_ui, 'AccountingUI', ui)
    monkeypatch.setattr(probe, 'scan', scan)
    monkeypatch.setattr('coretax_browser._atomic_checkpoint',
                        lambda path, value: summaries.append(deepcopy(value)))
    with pytest.raises(KeyboardInterrupt):
        probe.run_coverage_probe(None, run, tmp_path, max_pages=1, check_cancel=check_cancel)
    if stop_at == 'entry':
        assert not (tmp_path / 'mpn-coverage-probe').exists()
    assert len(summaries) == (1 if stop_at == 'after_scan' else 0)


def test_empty_witness_cannot_supply_positive_control():
    run,_,readers = witness([])
    with pytest.raises(MpnUnsupported, match='positive control'):
        probe.coverage_partition(run,readers)


@pytest.mark.parametrize('case',['match','missing','extra','changed','duplicate','foreign',
                                 'gap','filter','tamper','no_probe','nonempty_probe','typed'])
def test_coverage_replay_is_independent_of_summary(tmp_path,case):
    run,rows,readers = witness(['01012025','01012024','ambiguous'])
    p=probe.coverage_partition(run,readers)
    _,rule,expected=probe.coverage_cases(p)[2]
    initial={**deepcopy(p['query']),'Rows':50}
    initial['Filters'].append(rule)
    selected=[deepcopy(rows[-1])]
    if case=='missing':
        selected=[]
    if case=='extra':
        selected.append(deepcopy(rows[0]))
    if case=='changed':
        selected[0]['TransactionNumber']='changed'
    if case=='duplicate':
        selected.append(deepcopy(selected[0]))
    if case=='foreign':
        selected[0]['TaxpayerTIN']='0000000000000999'
    pages=[]
    parts=[(0,50,selected,'rounded'),(50,100,[],'empty-probe')]
    if case=='no_probe':
        parts.pop()
    if case=='nonempty_probe':
        parts[-1]=(50,100,selected,'empty-probe')
    for i,(first,total,data,state) in enumerate(parts,1):
        name=f'{i:06d}.json'
        raw=packet(data,first,total)
        (tmp_path/name).write_bytes(raw)
        pages.append({'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),
                      'request':{**deepcopy(initial),'First':first},'state':state,
                      'actual_rows':len(data),'literal_total':total})
    if case=='gap':
        pages[-1]['request']['First']=100
    if case=='filter':
        pages[0]['request']['Filters'][-1]['Value'].pop()
    if case=='typed':
        pages[0]['request']['Filters'][1]['Value']=False
    if case=='tamper':
        (tmp_path/pages[-1]['path']).write_bytes(b'{}')
    receipt={'pages':pages}
    if case in ('match','missing','extra','changed'):
        result=probe.replay_coverage_pages(run,tmp_path,receipt,initial,expected)
        assert result['match'] is (case=='match')
        assert result['missing']==int(case=='missing')
        assert result['extra']==int(case=='extra')
        assert result['changed']==int(case=='changed')
    else:
        with pytest.raises((MpnSafetyError,MpnUnsupported)):
            probe.replay_coverage_pages(run,tmp_path,receipt,initial,expected)


@pytest.mark.parametrize('flags',[[],['--mpn-only'],['--mpn-direct-api'],
    ['--mpn-only','--mpn-direct-api','--mpn-year-scoped'],
    ['--mpn-only','--mpn-direct-api','--mpn-period-probe']])
def test_coverage_cli_requires_explicit_all_years(monkeypatch,flags):
    import coretax
    def never(*args,**kwargs):
        pytest.fail('Invalid probe scope opened browser')
    monkeypatch.setattr(coretax,'sync_playwright',never)
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--mpn-coverage-probe',*flags])
    assert exc.value.code==2


@pytest.mark.parametrize('case',['match','ignored','false_empty'])
def test_live_candidate_probe_on_owned_browser_never_authorizes_scoped_only(browser,tmp_path,monkeypatch,case):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import mpn_custody
    from test_mpn_capture_browser import portal
    root=tmp_path/'job'
    root.mkdir()
    queries=[]
    with portal(browser,monkeypatch,direct_case='success',reference_labels=True,
                catalog_response=json.loads(catalog())) as (page,metrics):
        def route(route):
            q=route.request.post_data_json
            rule=next((f for f in q['Filters'] if f['PropertyName']=='PeriodCode'),None)
            if rule is None:
                route.fallback()
                return
            assert q['Rows']==50
            queries.append(rule['MatchMode'])
            rows=[]
            for file in sorted((root/'mpn').glob('*/*-list.json')):
                rows.extend(decode_mpn(file.read_bytes())['Payload']['Data'])
            if case=='false_empty':
                data=[]
            elif rule['MatchMode']=='isNull':
                data=[r for r in rows if r.get('PeriodCode') is None]
            elif case=='ignored':
                data=rows
            else:
                assert rule['MatchMode']=='notIn'
                data=[r for r in rows if r.get('PeriodCode') is not None
                      and r['PeriodCode'] not in rule['Value']]
            first=q['First']
            route.fulfill(body=packet(data if first==0 else [],first,first+50),
                          content_type='application/json')
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run=scope_run()
        collect_mpn(page,run,root,direct_api=True)
        assert run['complete']
        original=deepcopy(run)
        report=probe.run_coverage_probe(page,run,root,max_pages=3)
        assert run==original
        assert report['status']==('MATCH' if case=='match' else 'NOT_PROVEN')
        assert report['scoped_only_authorized'] is False
        assert report['null_positive_observed'] is False
        assert report['unknown_positive_observed'] is False
        assert 'year_scope_proof' not in run['mpn']
        assert queries.count('notIn')==6 and queries.count('isNull')==2
        with mpn_custody(run,root):
            pass
        if case=='match':
            assert all(report[name]['held_replay'] for name in (
                'not-in-year','not-in-known-control','not-in-known','is-null'))
        elif case=='false_empty':
            assert report['not-in-known-control']['status']=='MISMATCH'


def test_partition_never_reads_detail_streams():
    run, _, readers = witness(['01012025'])
    run['mpn']['bindings'].append({'kind': 'detail', 'path': 'unused'})
    readers.append(({'path': 'unused'}, object()))  # No seek or read methods.
    assert probe.coverage_partition(run, readers)['all_count'] == 1


@pytest.mark.parametrize('limit', ['request', 'receipt'])
def test_scan_charges_offset_growth_before_dispatch(tmp_path, monkeypatch, limit):
    run, rows, _ = witness(['01012025'])
    calls = []

    class UI:
        taxpayer = TAXPAYER
        reference_raw = catalog()

        def open(self):
            self.run = run
            self.list_snapshot = snapshot(rows)

        def _freeze_catalog(self):
            pass

        def _direct_page(self, kind, query, previous, *, period_probe):
            calls.append(query['First'])
            assert calls == [0]
            return dict(request=query, first=0, page_size=50, raw=packet(rows, 0, 50),
                        origin=probe.PROBE_ORIGIN, diagnostic_only=True)

    initial = {**snapshot(rows)['request'], 'Rows': 50}
    size = len(json.dumps(initial, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    if limit == 'receipt':
        monkeypatch.setattr(probe, 'COVERAGE_RECEIPT_QUERY_BUDGET', 2 * size)
    with pytest.raises(MpnUnsupported, match='query byte budget'):
        probe.scan(UI(), {}, probe.period_plan(catalog(), run['year']), tmp_path,
                   scoped=False, max_pages=2, request_byte_limit=size if limit == 'request' else size + 1)
    assert calls == [0]


def test_replay_rejects_case_alias_before_opening_pages(tmp_path):
    (tmp_path / '000002.JSON').write_bytes(b'alias')
    with pytest.raises(MpnSafetyError, match='case alias'):
        probe.replay_coverage_pages({}, tmp_path, {'pages': [{}, {}]}, {}, {})
