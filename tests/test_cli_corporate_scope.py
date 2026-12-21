"""Synthetic scoped selection; no browser, network, or real identifiers."""
import json
from pathlib import Path

import pytest

from coretax import _select_cli_tax_scope
from coretax_resume import load_resume_inventory


@pytest.mark.parametrize('mode', ['dom', 'json-only'])
def test_corporate_scope_persists_only_matching_record_ids(tmp_path, mode):
    inventory = {
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'records': [
            {'record_id': 'fake-1', 'key': 'k1',
             'meta': {'Jenis Pajak': 'PPN'}},
            {'record_id': 'fake-2', 'key': 'k2',
             'meta': {'Jenis Pajak': 'PPh Badan'}},
            {'record_id': 'fake-3', 'key': 'k3',
             'meta': {'Jenis Pajak': 'PPh Unifikasi'}},
        ],
        'scope_description': 'Synthetic inventory', 'complete': False,
    }
    (tmp_path / 'inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    chosen = _select_cli_tax_scope(inventory, tmp_path, scope_key='spt-badan-only', detail_source=mode)
    assert [r['record_id'] for r in chosen['records']] == ['fake-2']
    assert chosen['selection']['inventory_count'] == 3
    assert chosen['cli_detail_scope'] == 'spt-badan-only'
    assert 'mpn' not in chosen
    resumed, source = load_resume_inventory(tmp_path, detail_source=mode)
    assert source == mode
    assert [r['record_id'] for r in resumed['records']] == ['fake-2']
    with pytest.raises(ValueError):
        load_resume_inventory(tmp_path, detail_source='json-first')


def test_no_corporate_candidate_refuses_to_select(tmp_path):
    inventory = {
        'records': [{'record_id': 'fake-1', 'meta': {'Jenis Pajak': 'PPN'}}]}
    with pytest.raises(RuntimeError, match='No inventoried PPh Badan'):
        _select_cli_tax_scope(inventory, tmp_path, scope_key='spt-badan-only', detail_source='dom')
    assert not (tmp_path / 'selection.json').exists()


@pytest.mark.parametrize('scope_key,tax_name,expected_id', [
    ('spt-pph21-only', 'PPh Pasal 21/26', 'fake-21'),
    ('spt-unifikasi-only', 'PPh Unifikasi', 'fake-uni'),
    ('spt-ppn-only', 'PPN', 'fake-ppn'),
])
def test_masa_scope_persists_only_matching_record_ids(tmp_path, scope_key, tax_name, expected_id):
    inventory = {
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'records': [
            {'record_id': 'fake-badan', 'key': 'kb', 'meta': {'Jenis Pajak': 'PPh Badan'}},
            {'record_id': 'fake-21', 'key': 'k21', 'meta': {'Jenis Pajak': 'PPh Pasal 21/26'}},
            {'record_id': 'fake-uni', 'key': 'ku', 'meta': {'Jenis Pajak': 'PPh Unifikasi'}},
            {'record_id': 'fake-ppn', 'key': 'kp', 'meta': {'Jenis Pajak': 'PPN'}},
        ],
        'scope_description': 'Synthetic inventory', 'complete': False,
    }
    (tmp_path / 'inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    chosen = _select_cli_tax_scope(inventory, tmp_path, scope_key=scope_key, detail_source='dom')
    assert [r['record_id'] for r in chosen['records']] == [expected_id]
    assert chosen['selection']['inventory_count'] == 4
    assert chosen['cli_detail_scope'] == scope_key
    assert 'mpn' not in chosen
    resumed, source = load_resume_inventory(tmp_path, detail_source='dom')
    assert source == 'dom'
    assert [r['record_id'] for r in resumed['records']] == [expected_id]


def test_masa_scope_without_candidate_refuses(tmp_path):
    inventory = {
        'records': [{'record_id': 'fake-1', 'meta': {'Jenis Pajak': 'PPh Badan'}}]}
    with pytest.raises(RuntimeError, match='No inventoried PPN'):
        _select_cli_tax_scope(inventory, tmp_path, scope_key='spt-ppn-only', detail_source='dom')
    assert not (tmp_path / 'selection.json').exists()


@pytest.mark.parametrize('argv', [
    ['--spt-only', 'ppn', '--spt-badan-only'],
    ['--spt-only', 'bogus'],
    ['--spt-only', 'ppn', '--mpn-only'],
    ['--spt-only', 'ppn', '--detail-source', 'json-only'],
    ['--spt-only', 'ppn', '--inventory-only'],
])
def test_spt_only_rejects_invalid_or_incompatible_modes(argv):
    import coretax
    with pytest.raises(SystemExit, match='2'):
        coretax._main([*argv, '--non-interactive'])


@pytest.mark.parametrize('mode,diag_timing', [
    ('dom', ()), ('json-only', ()), ('json-only', ('l11a',)),
    ('json-only', ('l4',)), ('json-only', ('l4', 'l11a')),
])
def test_cli_runs_only_corporate_details_and_never_mpn(tmp_path, monkeypatch, mode, diag_timing):
    from types import SimpleNamespace
    import coretax
    from coretax_json import CORPORATE_L4_REFERENCE_URLS, CORPORATE_L11A_REFERENCE_URLS
    from spt_desktop import diagnostics
    from support_browser_protocol import SignalSource
    from test_diagnostics import records

    inv = {
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'taxpayer_name': 'Synthetic company',
        'records': [
            {'record_id': 'fake-1', 'key': 'k1', 'meta': {'Jenis Pajak': 'PPN'}},
            {'record_id': 'fake-2', 'key': 'k2', 'meta': {'Jenis Pajak': 'PPh Badan'}},
        ],
        'sources': [], 'audit': [], 'errors': [], 'inventory_complete': True,
        'scope_description': 'Synthetic submitted SPT',
    }
    output = tmp_path / 'result'
    selected_kinds = []
    captured_modes = []

    def make_inventory(page, npwp, year, basis, folder, **kwargs):
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / 'inventory.json').write_text(json.dumps(inv), encoding='utf-8')
        return inv

    def make_details(page, run, folder, **kwargs):
        captured_modes.append(kwargs['detail_source'])
        selected_kinds.extend(r['meta']['Jenis Pajak'] for r in run['records'])
        if kwargs['on_view'] is not None:
            kwargs['on_view']()
            emit(CORPORATE_L11A_REFERENCE_URLS['DEDUCTION_METHOD'])
            emit(CORPORATE_L4_REFERENCE_URLS['INCOME_EXCLUDED_FROM_TAX_FOR_CIT'])
        run['records'][0]['capture_complete'] = True
        run['complete'] = True

    def fail_mpn(*args, **kwargs):
        pytest.fail('MPN was called during Corporate-only capture')

    page = SimpleNamespace(set_viewport_size=lambda _: None,
                           is_closed=lambda: False, close=lambda: None)
    context = SignalSource()
    context.new_page = lambda: page
    context.close = lambda: None
    frame = SimpleNamespace(parent_frame=None)
    frame.page = SimpleNamespace(main_frame=frame)
    def emit(url):
        context.emit('request', SimpleNamespace(url=url, method='GET', resource_type='xhr',
                                                post_data=None, frame=frame))

    def authenticate(*args):
        assert len(context.listeners.get('request', ())) <= 1
        emit(CORPORATE_L11A_REFERENCE_URLS['DEDUCTION_METHOD'])
        emit(CORPORATE_L4_REFERENCE_URLS['TAX_OBJECT_CODE'])

    class Driver:
        def __enter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(
                launch_persistent_context=lambda *a, **kw: context))

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(coretax, 'sync_playwright', lambda: Driver())
    monkeypatch.setattr(coretax, 'system_ca_manager', lambda mgr: mgr)
    monkeypatch.setattr(coretax, 'authenticate', authenticate)
    monkeypatch.setattr(coretax, 'collect_inventory', make_inventory)
    monkeypatch.setattr(coretax, 'collect_details', make_details)
    monkeypatch.setattr(coretax, 'require_mpn', fail_mpn)
    monkeypatch.setattr(coretax, 'collect_mpn', fail_mpn)
    def saved(run, folder):
        run['output_files'] = ['resume.xlsx']
        return folder / 'resume.xlsx'

    monkeypatch.setattr(coretax, 'save_output', saved)
    options = ['--diag-' + form + '-catalog-timing' for form in diag_timing]
    with diagnostics.session(tmp_path, 'cli') as log:
        code = coretax._main(['--npwp', inv['npwp'], '--year', '2025',
                              '--output', str(output), '--spt-badan-only',
                              '--detail-source', mode, '--non-interactive', *options])
        assert log.flush()
    assert code == 0
    assert not context.listeners.get('request')
    events = records(tmp_path)
    counts = [(r['l11a_catalog_stage'], r['count']) for r in events
              if r['event'] == 'corporate.l11a_catalog_timing']
    assert counts == ([('before_view', 1), ('after_view', 1)] if 'l11a' in diag_timing else [])
    l4_counts = {(r['l4_catalog_stage'], r['l4_catalog_kind']): r['count'] for r in events
                 if r['event'] == 'corporate.l4_catalog_timing'}
    assert l4_counts == ({
        ('before_view', 'TAX_OBJECT_CODE'): 1, ('before_view', 'INCOME_EXCLUDED_FROM_TAX_FOR_CIT'): 0,
        ('after_view', 'TAX_OBJECT_CODE'): 0, ('after_view', 'INCOME_EXCLUDED_FROM_TAX_FOR_CIT'): 1,
    } if 'l4' in diag_timing else {})
    assert selected_kinds == ['PPh Badan']
    assert (output / 'selection.json').exists()
    # The saved DOM/Corporate subset must survive resume, without MPN.
    assert coretax._main(['--resume', str(output), '--spt-badan-only',
                          '--non-interactive']) == 0
    assert selected_kinds == ['PPh Badan', 'PPh Badan']
    assert captured_modes == [mode, mode]
    # A CLI resume that omits the explicit subset opt-in must never widen.
    with pytest.raises(SystemExit, match='2'):
        coretax._main(['--resume', str(output), '--non-interactive'])


@pytest.mark.parametrize('other_option', ['--inventory-only', '--from-json'])
def test_corporate_only_disallows_non_detail_modes(tmp_path, other_option):
    import coretax
    args = ['--spt-badan-only', other_option]
    if other_option == '--from-json':
        args.append(str(tmp_path / 'fake-run.json'))
    with pytest.raises(SystemExit, match='2'):
        coretax._main(args)


def test_corporate_only_resume_without_selection_fails_closed(tmp_path):
    import coretax
    existing = {
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'records': [{'record_id': 'fake-corp',
                     'meta': {'Jenis Pajak': 'PPh Badan'}}],
        'scope_description': 'Synthetic inventory',
    }
    (tmp_path / 'inventory.json').write_text(json.dumps(existing), encoding='utf-8')
    # No saved selection: a broad CLI run cannot be silently reinterpreted.
    with pytest.raises(SystemExit, match='2'):
        coretax._main(['--resume', str(tmp_path), '--spt-badan-only',
                       '--non-interactive'])


def _interrupted_ppn_scope_folder(tmp_path):
    """Durable PPN selection.json before the scoped run.json aggregate write."""
    inv = {
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'taxpayer_name': 'Synthetic company',
        'records': [
            {'record_id': 'fake-ppn', 'key': 'kp', 'meta': {'Jenis Pajak': 'PPN'}},
            {'record_id': 'fake-badan', 'key': 'kb', 'meta': {'Jenis Pajak': 'PPh Badan'}},
        ],
        'sources': [], 'audit': [], 'errors': [], 'inventory_complete': True,
        'scope_description': 'Synthetic submitted SPT',
    }
    folder = tmp_path / 'result'
    folder.mkdir()
    (folder / 'inventory.json').write_text(json.dumps(inv), encoding='utf-8')
    chosen = _select_cli_tax_scope(inv, folder, scope_key='spt-ppn-only', detail_source='dom')
    assert chosen['cli_detail_scope'] == 'spt-ppn-only'
    # Crash window: selection.json moved atomically into place with the scope,
    # but the scoped run.json overwrite has not happened. run.json is still the
    # broad, un-scoped inventory checkpoint.
    (folder / 'run.json').write_text(json.dumps(inv), encoding='utf-8')
    saved_selection = json.loads((folder / 'selection.json').read_text(encoding='utf-8'))
    assert saved_selection['cli_detail_scope'] == 'spt-ppn-only'
    assert saved_selection['selected_ids'] == ['fake-ppn']
    return folder


def test_interrupted_scoped_resume_refuses_before_browser(tmp_path, monkeypatch):
    import coretax
    folder = _interrupted_ppn_scope_folder(tmp_path)

    def no_browser(*args, **kwargs):
        pytest.fail('browser launched before resume scope validation')

    def no_mpn(*args, **kwargs):
        pytest.fail('MPN collected outside the saved single-type scope')

    monkeypatch.setattr(coretax, 'sync_playwright', no_browser)
    monkeypatch.setattr(coretax, 'require_mpn', no_mpn)
    monkeypatch.setattr(coretax, 'collect_mpn', no_mpn)

    # Plain resume after the selection/run.json crash window must not widen.
    with pytest.raises(SystemExit, match='2'):
        coretax._main(['--resume', str(folder), '--non-interactive'])
    # Resuming as a different tax type is also refused before browser startup.
    with pytest.raises(SystemExit, match='2'):
        coretax._main(['--resume', str(folder), '--spt-only', 'badan', '--non-interactive'])


def test_interrupted_scoped_resume_matching_scope_skips_mpn(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import coretax
    from support_browser_protocol import SignalSource

    folder = _interrupted_ppn_scope_folder(tmp_path)
    selected_kinds = []

    def make_details(page, run, folder, **kwargs):
        selected_kinds.extend(r['meta']['Jenis Pajak'] for r in run['records'])
        for record in run['records']:
            record['capture_complete'] = True
        run['complete'] = True

    def fail_mpn(*args, **kwargs):
        pytest.fail('MPN was collected during a scoped resume')

    page = SimpleNamespace(set_viewport_size=lambda _: None,
                           is_closed=lambda: False, close=lambda: None)
    context = SignalSource()
    context.new_page = lambda: page
    context.close = lambda: None

    class Driver:
        def __enter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(
                launch_persistent_context=lambda *a, **kw: context))

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(coretax, 'sync_playwright', lambda: Driver())
    monkeypatch.setattr(coretax, 'system_ca_manager', lambda manager: manager)
    monkeypatch.setattr(coretax, 'authenticate', lambda *args: None)
    monkeypatch.setattr(coretax, 'collect_details', make_details)
    monkeypatch.setattr(coretax, 'require_mpn', fail_mpn)
    monkeypatch.setattr(coretax, 'collect_mpn', fail_mpn)

    def saved(run, output_folder):
        run['output_files'] = ['resume.xlsx']
        return output_folder / 'resume.xlsx'

    monkeypatch.setattr(coretax, 'save_output', saved)

    code = coretax._main(['--resume', str(folder), '--spt-only', 'ppn',
                          '--detail-source', 'dom', '--non-interactive'])
    assert code == 0
    assert selected_kinds == ['PPN']


def test_legacy_badan_unreadable_aggregate_refuses_flagless_resume(tmp_path, monkeypatch):
    import coretax
    inv = {
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'taxpayer_name': 'Synthetic company',
        'records': [
            {'record_id': 'fake-ppn', 'key': 'kp', 'meta': {'Jenis Pajak': 'PPN'}},
            {'record_id': 'fake-2', 'key': 'k2', 'meta': {'Jenis Pajak': 'PPh Badan'}},
        ],
        'sources': [], 'audit': [], 'errors': [], 'inventory_complete': True,
        'scope_description': 'Synthetic submitted SPT',
    }
    folder = tmp_path / 'legacy-badan'
    folder.mkdir()
    (folder / 'inventory.json').write_text(json.dumps(inv), encoding='utf-8')
    _select_cli_tax_scope(inv, folder, scope_key='spt-badan-only', detail_source='dom')
    # Old-format selection.json predates the durable scope key.
    manifest = json.loads((folder / 'selection.json').read_text(encoding='utf-8'))
    manifest.pop('cli_detail_scope', None)
    (folder / 'selection.json').write_text(json.dumps(manifest), encoding='utf-8')
    # Existing aggregate is present but unreadable/malformed (sharing violation / torn write).
    (folder / 'run.json').write_text('{ broken aggregate : ,,,', encoding='utf-8')

    def no_browser(*args, **kwargs):
        pytest.fail('browser launched before fail-closed resume refusal')

    def no_mpn(*args, **kwargs):
        pytest.fail('MPN collected on an unreadable legacy aggregate')

    monkeypatch.setattr(coretax, 'sync_playwright', no_browser)
    monkeypatch.setattr(coretax, 'require_mpn', no_mpn)
    monkeypatch.setattr(coretax, 'collect_mpn', no_mpn)

    with pytest.raises(SystemExit, match='2'):
        coretax._main(['--resume', str(folder), '--non-interactive'])


@pytest.mark.parametrize('bad_scope', [None, 'spt-bogus-only'])
def test_invalid_persisted_scope_refused_before_browser(tmp_path, monkeypatch, bad_scope):
    import coretax
    folder = _interrupted_ppn_scope_folder(tmp_path)
    manifest = json.loads((folder / 'selection.json').read_text(encoding='utf-8'))
    manifest['cli_detail_scope'] = bad_scope  # None serializes to JSON null
    (folder / 'selection.json').write_text(json.dumps(manifest), encoding='utf-8')

    def no_browser(*args, **kwargs):
        pytest.fail('browser launched before invalid-scope refusal')

    def no_mpn(*args, **kwargs):
        pytest.fail('MPN collected for an invalid persisted scope')

    monkeypatch.setattr(coretax, 'sync_playwright', no_browser)
    monkeypatch.setattr(coretax, 'require_mpn', no_mpn)
    monkeypatch.setattr(coretax, 'collect_mpn', no_mpn)

    with pytest.raises(SystemExit, match='2'):
        coretax._main(['--resume', str(folder), '--non-interactive'])


@pytest.mark.parametrize('flag', ['--diag-l11a-catalog-timing', '--diag-l4-catalog-timing'])
@pytest.mark.parametrize('extra', [
    ['--detail-source', 'dom'],
    ['--detail-source', 'json-only', '--resume', 'synthetic-resume'],
    ['--detail-source', 'json-only', '--reuse-browser', 'http://127.0.0.1:9001'],
])
def test_catalog_timing_requires_a_fresh_owned_json_only_run(flag, extra, capsys):
    import coretax
    with pytest.raises(SystemExit, match='2'):
        coretax._main(['--spt-badan-only', flag, *extra])
    assert 'requires a fresh --detail-source json-only --spt-badan-only' in capsys.readouterr().err
