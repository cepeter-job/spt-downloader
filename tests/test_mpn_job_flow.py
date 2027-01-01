"""Full jobs require MPN before browser close; limited/offline jobs stay explicit."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_mpn import scope_run
from support_runs import fixture_run
from support_selected_capture import synthetic_browser


def capture_result(run, *, complete=True, detail_source='dom'):
    from coretax_mpn import require_mpn
    before = run['complete']
    run['complete'] = False
    value = require_mpn(run, detail_source)
    value.update(status='COMPLETE' if complete else 'PARTIAL', inventory_complete=complete,
                 details_complete=complete)
    run['complete'] = before and complete
    return run


@pytest.mark.parametrize('mpn_complete', [True, False])
@pytest.mark.parametrize('detail_source', ['dom', 'json-first'])
def test_mpn_tool_collects_then_closes_browser(tmp_path, monkeypatch, mpn_complete, detail_source):
    from spt_desktop import worker
    state = {}
    synthetic_browser(worker, monkeypatch, state)
    scope = scope_run()
    keys = ('npwp', 'year', 'year_basis', 'taxpayer_name', 'sources')
    monkeypatch.setattr(worker, 'bind_mpn_taxpayer', lambda *args: {key: scope[key] for key in keys})

    def mpn(page, data, folder, **kwargs):
        assert not state.get('browser_closed') and not state.get('driver_closed')
        assert not data['records']
        assert kwargs['direct_api'] is True
        assert kwargs['detail_source'] == detail_source
        kwargs['check_cancel']()
        kwargs['on_progress'](0, 0, 0)
        return capture_result(data, complete=mpn_complete, detail_source=detail_source)

    monkeypatch.setattr(worker, 'collect_mpn', mpn)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    events = []
    result = worker.run_job(scope['npwp'], 2025, tmp_path / 'root', 'synthetic-mpn-flow',
                            'msedge', True, events.append, lambda: False, requests=object(),
                            mpn_only=True, detail_source=detail_source)
    assert result == (0 if mpn_complete else 2)
    assert state['browser_closed'] and state['driver_closed']
    assert events[-1]['status'] == ('COMPLETE' if mpn_complete else 'PARTIAL')
    assert (Path(events[-1]['output']) / 'MPN_2025.xlsx').is_file()
    manifest = next((tmp_path / 'root').glob('scope-coverage-*.json'))
    coverage = json.loads(manifest.read_text(encoding='utf-8'))
    assert coverage['tools']['mpn']['proof_status'] == ('COMPLETE' if mpn_complete else 'PARTIAL')
    assert not (tmp_path / 'root' / 'jobs' / 'synthetic-mpn-flow' / 'selection.json').exists()
    assert any(event['stage'] == 'mpn' for event in events)
    if not mpn_complete:
        assert all(event['percent'] < 100 for event in events)


def test_stop_during_spt_never_starts_a_later_mpn_stage(tmp_path, monkeypatch):
    from spt_desktop import worker
    state = {}
    synthetic_browser(worker, monkeypatch, state)
    run = scope_run()
    monkeypatch.setattr(worker, 'collect_inventory', lambda *args, **kwargs: run)
    def stop(*args, **kwargs):
        raise worker.CaptureCancelled('Synthetic Stop')
    monkeypatch.setattr(worker, 'collect_details', stop)
    def never(*args, **kwargs):
        pytest.fail('MPN started after Stop')
    monkeypatch.setattr(worker, 'collect_mpn', never, raising=False)
    events = []
    result = worker.run_job(run['npwp'], 2025, tmp_path, 'synthetic-stop', 'msedge', True,
                            events.append, lambda: False, requests=object())
    assert result == 4 and events[-1]['status'] == 'CANCELLED'
    assert not any(event['stage'] == 'mpn' for event in events)


@pytest.mark.parametrize('empty', [True, False])
def test_spt_worker_skips_mpn_for_empty_or_populated_inventory(tmp_path, monkeypatch, empty):
    from spt_desktop import worker
    state = {}
    synthetic_browser(worker, monkeypatch, state)
    run = scope_run() if empty else fixture_run()
    run['sources'] = scope_run()['sources']
    run['inventory_complete'] = True
    def inventory(page, npwp, year, basis, folder, **kwargs):
        (folder / 'inventory.json').write_text(json.dumps(run), encoding='utf-8')
        return run
    monkeypatch.setattr(worker, 'collect_inventory', inventory)
    def details(page, data, folder, **kwargs):
        data['complete'] = True
        return data
    monkeypatch.setattr(worker, 'collect_details', details)
    def never(*args, **kwargs):
        pytest.fail('MPN collected during SPT-only export')
    monkeypatch.setattr(worker, 'collect_mpn', never, raising=False)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    request = SimpleNamespace(request=lambda kind, payload, percent:
                              {'selected_ids': [record['record_id'] for record in payload['records']]})
    events = []
    result = worker.run_job(run['npwp'], 2025, tmp_path / 'root', 'synthetic-mpn-off',
                            'msedge', True, events.append, lambda: False, requests=request)
    assert result == 0
    assert events[-1]['status'] == 'COMPLETE'
    assert not any(event['stage'] == 'mpn' for event in events)


@pytest.mark.parametrize(('inventory_only', 'direct_api', 'mpn_only', 'mpn_complete'), [
    (False, False, False, True), (False, True, False, True), (True, False, False, True),
    (False, False, True, True), (False, True, True, True), (False, True, True, False),
])
def test_cli_live_full_job_adds_mpn_before_cleanup_but_inventory_only_does_not(
        tmp_path, monkeypatch, inventory_only, direct_api, mpn_only, mpn_complete):
    import coretax
    calls = []
    run = scope_run()
    page = SimpleNamespace(set_viewport_size=lambda _: None, is_closed=lambda: False,
                           close=lambda: calls.append('page-close'))
    context = SimpleNamespace(new_page=lambda: page, close=lambda: calls.append('context-close'))
    manager = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **k: context))
    class Engine:
        def __enter__(self):
            return manager
        def __exit__(self, *args):
            pass
    monkeypatch.setattr(coretax, 'sync_playwright', Engine)
    monkeypatch.setattr(coretax, 'authenticate', lambda *args: None)
    def inventory(*args, **kwargs):
        assert not mpn_only
        return deepcopy(run)
    monkeypatch.setattr(coretax, 'collect_inventory', inventory)
    def bind(page, npwp, year):
        assert mpn_only and (npwp, year) == (run['npwp'], run['year'])
        calls.append('bind')
        return {key: run[key] for key in ('npwp', 'year', 'year_basis', 'taxpayer_name', 'sources')}
    monkeypatch.setattr(coretax, 'bind_mpn_taxpayer', bind)
    def details(page, data, folder, **kwargs):
        assert not mpn_only
        calls.append('SPT')
        data['complete'] = True
        return data
    monkeypatch.setattr(coretax, 'collect_details', details)
    def mpn(page, data, folder, **kwargs):
        assert 'page-close' not in calls and 'context-close' not in calls
        assert kwargs.get('direct_api', False) is direct_api
        assert kwargs.get('scoped_only', False) is False
        calls.append('MPN')
        if mpn_only:
            assert data['records'] == [] and data['cli_detail_scope'] == 'mpn-only'
        return capture_result(data, complete=mpn_complete)
    monkeypatch.setattr(coretax, 'collect_mpn', mpn, raising=False)
    args = ['--npwp', run['npwp'], '--year', '2025', '--output', str(tmp_path / 'output'), '--non-interactive']
    if inventory_only:
        args.append('--inventory-only')
    if direct_api:
        args.append('--mpn-direct-api')
    if mpn_only:
        args.append('--mpn-only')
    result = coretax._main(args)
    if inventory_only:
        assert result == 2 and 'SPT' not in calls and 'MPN' not in calls
        assert not (tmp_path / 'output' / 'MPN_2025.xlsx').exists()
    elif mpn_only:
        assert result == (0 if mpn_complete else 2)
        assert calls.index('bind') < calls.index('MPN') < calls.index('page-close')
        assert 'SPT' not in calls
        output = tmp_path / 'output'
        assert {f.name for f in output.glob('*.xlsx')} == {'MPN_2025.xlsx', 'resume.xlsx'}
        saved = json.loads((output / 'run.json').read_text(encoding='utf-8'))
        assert saved['cli_detail_scope'] == 'mpn-only' and saved['complete'] is mpn_complete
        assert not (output / 'inventory.json').exists()
        with pytest.raises(SystemExit) as exc:
            coretax._main(['--resume', str(output)])
        assert exc.value.code == 2
    else:
        assert result == 0 and calls.index('SPT') < calls.index('MPN') < calls.index('page-close')
        assert (tmp_path / 'output' / 'MPN_2025.xlsx').is_file()


@pytest.mark.parametrize('mpn_only', [False, True])
def test_cli_scoped_only_forwards_direct_and_scoped_options(tmp_path, monkeypatch, mpn_only):
    import coretax
    calls = []
    run = scope_run()
    page = SimpleNamespace(set_viewport_size=lambda _: None, is_closed=lambda: False,
                           close=lambda: calls.append('page-close'))
    context = SimpleNamespace(new_page=lambda: page, close=lambda: calls.append('context-close'))
    manager = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **k: context))
    class Engine:
        def __enter__(self):
            return manager
        def __exit__(self, *args):
            pass
    monkeypatch.setattr(coretax, 'sync_playwright', Engine)
    monkeypatch.setattr(coretax, 'authenticate', lambda *args: None)
    if mpn_only:
        monkeypatch.setattr(coretax, 'bind_mpn_taxpayer',
                            lambda page, npwp, year: {key: run[key] for key in (
                                'npwp', 'year', 'year_basis', 'taxpayer_name', 'sources')})
    else:
        monkeypatch.setattr(coretax, 'collect_inventory', lambda *args, **kwargs: deepcopy(run))
        def details(page, data, folder, **kwargs):
            calls.append('SPT')
            data['complete'] = True
            return data
        monkeypatch.setattr(coretax, 'collect_details', details)
    options = {}
    def mpn(page, data, folder, **kwargs):
        assert 'page-close' not in calls and 'context-close' not in calls
        if mpn_only:
            assert data['records'] == [] and data['cli_detail_scope'] == 'mpn-only'
            assert 'mpn' not in data
        else:
            assert data['mpn']['status'] == 'PENDING'
        options.update(kwargs)
        calls.append('MPN')
        return capture_result(data)
    monkeypatch.setattr(coretax, 'collect_mpn', mpn, raising=False)
    args = [
        '--npwp', run['npwp'], '--year', '2025', '--output', str(tmp_path / 'output'),
        '--non-interactive', '--mpn-direct-api', '--mpn-scoped-only']
    if mpn_only:
        args.append('--mpn-only')
    result = coretax._main(args)
    assert result == 0
    if mpn_only:
        assert 'SPT' not in calls
    else:
        assert calls.index('SPT') < calls.index('MPN')
    assert calls.index('MPN') < calls.index('page-close')
    assert options == {'max_pages': 1000, 'detail_source': 'dom',
                       'direct_api': True, 'scoped_only': True}
    assert (tmp_path / 'output' / 'MPN_2025.xlsx').is_file()


def test_offline_legacy_export_never_fetches_or_fabricates_mpn(tmp_path, monkeypatch):
    import coretax
    run = scope_run()
    source = tmp_path / 'source.json'
    source.write_text(json.dumps(run), encoding='utf-8')
    def never(*args, **kwargs):
        pytest.fail('Offline legacy export opened the browser')
    monkeypatch.setattr(coretax, 'sync_playwright', never)
    monkeypatch.setattr(coretax, 'collect_mpn', never, raising=False)
    assert coretax._main(['--from-json', str(source), '--output', str(tmp_path / 'offline')]) == 0
    assert not (tmp_path / 'offline' / 'MPN_2025.xlsx').exists()


@pytest.mark.parametrize('flags', [
    ['--year-basis', 'submission'], ['--spt-only', 'badan'], ['--inventory-only'],
    ['--detail-limit', '1'], ['--detail-source', 'json-only'], ['--resume', 'unused'],
    ['--from-json', 'unused'], ['--reuse-browser', 'http://localhost:1234'],
    ['--pilot-direct-pagination'], ['--direct-pagination-baseline', 'unused'],
    ['--reset-build-pins'],
])
def test_cli_mpn_only_rejects_incompatible_flags_before_browser(monkeypatch, flags):
    import coretax
    def never(*args, **kwargs):
        pytest.fail('Invalid scope opened browser')
    monkeypatch.setattr(coretax, 'sync_playwright', never)
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--mpn-only', *flags])
    assert exc.value.code == 2


def test_cli_mpn_only_refuses_existing_output(tmp_path, monkeypatch):
    import coretax
    sentinel = tmp_path / 'keep.txt'
    sentinel.write_text('unchanged')
    def never(*args, **kwargs):
        pytest.fail('Existing output opened browser')
    monkeypatch.setattr(coretax, 'sync_playwright', never)
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--mpn-only', '--npwp', scope_run()['npwp'], '--year', '2025',
                       '--output', str(tmp_path)])
    assert exc.value.code == 2
    assert sentinel.read_text() == 'unchanged'


@pytest.mark.parametrize('flags', [[], ['--mpn-only'], ['--mpn-direct-api']])
def test_mpn_period_probe_requires_explicit_owned_cli_scope(monkeypatch, flags):
    import coretax
    def never(*args, **kwargs):
        pytest.fail('Invalid experimental scope opened browser')
    monkeypatch.setattr(coretax, 'sync_playwright', never)
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--mpn-period-probe', *flags])
    assert exc.value.code == 2
