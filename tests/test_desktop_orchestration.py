"""The orchestration test mocks only browser capture and uses real Excel publication."""
import importlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from support_runs import fixture_run


def worker():
    assert importlib.util.find_spec('spt_desktop.worker'), 'Background worker is missing'
    return importlib.import_module('spt_desktop.worker')


from support_selected_capture import (
    synthetic_browser
)

def test_complete_event_is_after_browser_cleanup_and_verified_downloads(tmp_path,monkeypatch):
    module=worker()
    state={}
    synthetic_browser(module,monkeypatch,state)
    run=fixture_run()
    run['inventory_complete']=True
    def inventory(page,npwp,year,basis,folder,**kwargs):
        (folder/'inventory.json').write_text(json.dumps(run),encoding='utf-8')
        return run
    monkeypatch.setattr(module,'collect_inventory',inventory)
    def details(page,data,folder,**kwargs):
        data['complete']=True
        kwargs['on_progress'](data,len(data['records']))
        return data
    monkeypatch.setattr(module,'collect_details',details)
    downloads=tmp_path/'Redirected Downloads'
    monkeypatch.setattr(module,'downloads_folder',lambda:downloads)
    messages=[]
    def emit(event):
        if event['type']=='terminal':assert state['browser_closed'] and state['driver_closed']
        messages.append(event)
    def choose(kind, payload, percent):
        assert kind == 'selection'
        return {'selected_ids': [record['record_id'] for record in payload['records']]}
    result=module.run_job('0000000000000001','2025',tmp_path/'workspace','synthetic-job','msedge',True,
                          emit,lambda:False,requests=SimpleNamespace(request=choose))
    assert result==0
    assert messages[-1]['status']=='COMPLETE' and messages[-1]['percent']==100
    assert (Path(messages[-1]['output'])/'resume.xlsx').is_file()
    assert not state.get('mpn_captured')
    assert not list(downloads.rglob('*.json'))


@pytest.mark.parametrize('detail_source,expected', [('dom', None), ('json-first', 'all')])
def test_worker_forwards_masa_direct_grid_default_for_json_first(
        tmp_path, monkeypatch, detail_source, expected):
    module = worker()
    state = {}
    synthetic_browser(module, monkeypatch, state)
    run = fixture_run()
    run['inventory_complete'] = True

    def inventory(page, npwp, year, basis, folder, **kwargs):
        (folder / 'inventory.json').write_text(json.dumps(run), encoding='utf-8')
        return run

    monkeypatch.setattr(module, 'collect_inventory', inventory)
    seen = {}

    def details(page, data, folder, **kwargs):
        seen['detail_source'] = kwargs.get('detail_source')
        seen['masa_api_first'] = kwargs.get('masa_api_first')
        data['complete'] = True
        kwargs['on_progress'](data, len(data['records']))
        return data

    monkeypatch.setattr(module, 'collect_details', details)
    monkeypatch.setattr(module, 'downloads_folder', lambda: tmp_path / 'Downloads')

    def choose(kind, payload, percent):
        assert kind == 'selection'
        return {'selected_ids': [record['record_id'] for record in payload['records']]}

    result = module.run_job('0000000000000001', '2025', tmp_path / 'workspace',
                            'synthetic-masa-default', 'msedge', True, lambda event: None,
                            lambda: False, requests=SimpleNamespace(request=choose),
                            detail_source=detail_source)
    assert result == 0
    assert seen == {
        'detail_source': detail_source if detail_source == 'json-first' else None,
        'masa_api_first': expected,
    }


def test_worker_emits_one_reviewed_progress_line_for_json_dom_fallback(tmp_path, monkeypatch):
    from spt_desktop.event_messages import annotate_message
    module = worker()
    state = {}
    synthetic_browser(module, monkeypatch, state)
    run = fixture_run()
    run['inventory_complete'] = True

    def inventory(page, npwp, year, basis, folder, **kwargs):
        (folder / 'inventory.json').write_text(json.dumps(run), encoding='utf-8')
        return run

    monkeypatch.setattr(module, 'collect_inventory', inventory)

    def details(page, data, folder, **kwargs):
        data['records'][4]['detail_source'] = {
            'version': 1, 'requested': 'json-first', 'used': 'dom',
            'source_reason': 'capture_incomplete'}
        data['complete'] = True
        for ordinal in range(1, len(data['records']) + 1):
            kwargs['on_progress'](data, ordinal)
        return data

    monkeypatch.setattr(module, 'collect_details', details)
    monkeypatch.setattr(module, 'downloads_folder', lambda: tmp_path / 'Downloads')

    def choose(kind, payload, percent):
        assert kind == 'selection'
        return {'selected_ids': [record['record_id'] for record in payload['records']]}

    messages = []
    result = module.run_job('0000000000000001', '2025', tmp_path / 'workspace',
                            'synthetic-masa-fallback', 'msedge', True, messages.append,
                            lambda: False, requests=SimpleNamespace(request=choose),
                            detail_source='json-first')
    assert result == 0
    coded = [annotate_message(event, 'export') for event in messages if 'message' in event]
    fallbacks = [event for event in coded
                 if event.get('message_code', '').startswith('progress.detail_fallback')]
    assert len(fallbacks) == 1
    assert fallbacks[0]['message_code'] == 'progress.detail_fallback.capture_incomplete'
    assert (fallbacks[0]['processed'], fallbacks[0]['total'], fallbacks[0]['verified']) == (5, 5, 5)


@pytest.mark.parametrize(('scoped_only', 'replace_root'), [(False, False), (True, False), (True, True)])
def test_mpn_tool_publishes_without_collecting_or_selecting_spt(tmp_path, monkeypatch, scoped_only, replace_root):
    from spt_desktop import paths

    module = worker()
    state = {}
    synthetic_browser(module, monkeypatch, state)
    fixture = fixture_run()
    scope = {key: fixture[key] for key in ('npwp', 'year', 'year_basis', 'taxpayer_name', 'sources')}
    monkeypatch.setattr(module, 'bind_mpn_taxpayer', lambda *args, **kwargs: scope)
    downloads = tmp_path / 'Downloads'
    monkeypatch.setattr(module, 'downloads_folder', lambda: downloads)
    workspace = tmp_path / 'workspace'
    options = {}
    if replace_root:
        downloads.mkdir()
        options['storage_folder'] = paths.snapshot_storage_folder(workspace, lambda: downloads)
        original = paths._storage_identities

        def replace_after_check(path):
            identities = original(path)
            downloads.rename(tmp_path / 'Previous Downloads')
            downloads.mkdir()
            return identities

        monkeypatch.setattr(paths, '_storage_identities', replace_after_check)

    def unexpected(*args, **kwargs):
        pytest.fail('Standalone MPN asked to collect or select SPT')

    monkeypatch.setattr(module, 'collect_inventory', unexpected)
    monkeypatch.setattr(module, 'collect_details', unexpected)
    messages = []
    result = module.run_job('0000000000000001', '2025', workspace,
                            'synthetic-mpn', 'msedge', True, messages.append, lambda: False,
                            requests=SimpleNamespace(request=unexpected), mpn_only=True,
                             mpn_scoped_only=scoped_only, **options)

    if replace_root:
        assert result == 1 and state['mpn_captured']
        assert messages[-1]['output'] is None
        assert not list(downloads.iterdir())
        assert not list((tmp_path / 'Previous Downloads').iterdir())
        return
    assert result == 0 and state['mpn_captured']
    assert state['mpn_direct_api'] is True
    assert state['mpn_scoped_only'] is scoped_only
    assert state['browser_closed'] and state['driver_closed']
    assert messages[-1]['status'] == 'COMPLETE'
    output = Path(messages[-1]['output'])
    assert {file.name for file in output.iterdir()} == {'MPN_2025.xlsx', 'resume.xlsx'}


def test_stop_during_inventory_closes_browser_and_never_publishes(tmp_path,monkeypatch):
    module=worker()
    state={}
    synthetic_browser(module,monkeypatch,state)
    def inventory(*args,**kwargs):raise module.CaptureCancelled('synthetic stop')
    monkeypatch.setattr(module,'collect_inventory',inventory)
    downloads=tmp_path/'Downloads'
    monkeypatch.setattr(module,'downloads_folder',lambda:downloads)
    messages=[]
    result=module.run_job('0000000000000001','2025',tmp_path/'workspace','synthetic-job','msedge',True,messages.append,lambda:False)
    assert result==4
    assert state['browser_closed'] and state['driver_closed']
    assert messages[-1]['status']=='CANCELLED' and messages[-1]['percent']<100
    assert not downloads.exists()


def test_credential_or_browser_exception_cannot_leak_secret_into_events(tmp_path,monkeypatch):
    module=worker()
    class Manager:
        def __enter__(self):raise RuntimeError('SYNTHETIC_SECRET_DO_NOT_LOG')
        def __exit__(self,*args):pass
    monkeypatch.setattr(module,'playwright_factory',Manager)
    messages=[]
    result=module.run_job('0000000000000001','2025',tmp_path/'workspace','synthetic-job','msedge',True,messages.append,lambda:False)
    assert result==1
    assert messages[-1]['status']=='ERROR'
    assert 'SYNTHETIC_SECRET_DO_NOT_LOG' not in str(messages)



@pytest.mark.parametrize(('account', 'storage_folder'), [('', None), ('SYNTHETIC_ACCOUNT', 'Synthetic folder')])
@pytest.mark.parametrize('scoped_only', [False, True])
def test_worker_main_json_stays_on_original_stdout_when_diagnostics_are_redirected(
        tmp_path, account, storage_folder, scoped_only):
    import json,subprocess,sys
    source=Path(__file__).resolve().parents[1]
    script="""import io,json,sys
from spt_desktop import worker
job_id='synthetic-stream'
start={'job_id':job_id,'command':'start'}
if EXPECTED_STORAGE is not None:start['storage_folder']=EXPECTED_STORAGE
sys.stdin=io.StringIO(json.dumps(start)+'\\n')
def synthetic_run(npwp,year,root,job_id,browser,headless,emit,cancelled,*,requests,account,
                  mpn_only=False,mpn_scoped_only=False,storage_folder=None):
    assert requests is not None
    assert account == EXPECTED_ACCOUNT
    assert storage_folder == EXPECTED_STORAGE
    assert mpn_only == mpn_scoped_only == EXPECTED_SCOPED_ONLY
    print('SYNTHETIC_DIAGNOSTIC_ONLY')
    emit({'job_id':job_id,'type':'progress','percent':20,'message':'Synthetic progress'})
    emit({'job_id':job_id,'type':'terminal','status':'BLOCKED','percent':20,'output':None})
    return 3
worker.run_job=synthetic_run
arguments=['--npwp','0000000000000001','--year','2025','--root','fixture-unused','--job-id',job_id]
if EXPECTED_ACCOUNT:arguments.extend(['--account',EXPECTED_ACCOUNT])
if EXPECTED_SCOPED_ONLY:arguments.extend(['--mpn-only','--mpn-scoped-only'])
raise SystemExit(worker.main(arguments))
"""
    script=script.replace('EXPECTED_ACCOUNT',repr(account)).replace('EXPECTED_SCOPED_ONLY',repr(scoped_only))
    script=script.replace('EXPECTED_STORAGE',repr(storage_folder))
    result=subprocess.run([sys.executable,'-c',script],cwd=source,capture_output=True,text=True,timeout=10)
    assert result.returncode==3
    messages=[json.loads(line) for line in result.stdout.splitlines()]
    assert [m['type'] for m in messages]==['progress','terminal']
    assert 'SYNTHETIC_DIAGNOSTIC_ONLY' in result.stderr
    assert 'SYNTHETIC_DIAGNOSTIC_ONLY' not in result.stdout


def test_workspace_scope_is_bound_to_worker_start():
    from types import SimpleNamespace
    from spt_desktop.worker import _export_start_values

    args = SimpleNamespace(workspace_scope=True, npwp=None, year=None, account=None)
    assert _export_start_values(
        args, {'npwp': '0000000000000001', 'year': '2025', 'account': 'SYNTHETIC'}
    ) == ('0000000000000001', '2025', 'SYNTHETIC')
    with pytest.raises(ValueError):
        _export_start_values(args, None)
    with pytest.raises(ValueError):
        _export_start_values(args, {'npwp': '0000000000000001', 'year': '2025', 'account': '', 'extra': True})


def test_ews_workspace_keeps_only_my_task_cases_in_the_selected_period(tmp_path):
    from spt_desktop.kkp_ews import EwsRefused, _cases_in_workspace, _verify_selected_scope

    match = {'tin': '0000000000000001', 'tax_year': '2025', 'taxpayer_name': 'Synthetic WP'}
    unrelated = {**match, 'tin': '0000000000000002'}
    selected = [match['tin'], match['tax_year']]
    assert _cases_in_workspace([unrelated, match], selected) == [match]
    with pytest.raises(EwsRefused):
        _cases_in_workspace([unrelated], selected)
    path = tmp_path / '0000000000000001 - Synthetic WP' / '2025'
    _verify_selected_scope(path, match, selected)
    with pytest.raises(EwsRefused):
        _verify_selected_scope(path, match, [match['tin'], '2024'])
