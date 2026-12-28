"""CLI terminal outcomes survive failed checkpoints and owned resource cleanup."""
from copy import deepcopy
import errno
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import coretax_browser as driver

from test_mpn import scope_run


PRIVATE = 'SYNTHETIC-PRIVATE-EXCEPTION-CONTENT'


@pytest.fixture
def cli(tmp_path, monkeypatch):
    import coretax
    state = SimpleNamespace(run=scope_run(), closed=[], failures={}, exports=0)
    folder = tmp_path / 'output'
    folder.mkdir()
    # Exercise real existing output scope/proof, rather than an opaque sentinel.
    coretax.save_output(deepcopy(state.run), folder)
    old = (folder / 'run.json').read_bytes()
    state.workbook = (folder / 'resume.xlsx').read_bytes()
    state.real_export = coretax.save_output

    def close(kind):
        state.closed.append(kind)
        if kind in state.failures:
            raise state.failures[kind]

    page = SimpleNamespace(set_viewport_size=lambda _: None, is_closed=lambda: False,
                           close=lambda: close('page'))
    context = SimpleNamespace(new_page=lambda: page, close=lambda: close('context'))
    class Driver:
        def __enter__(self):
            if 'startup' in state.failures:
                raise state.failures['startup']
            return SimpleNamespace(chromium=SimpleNamespace(
                launch_persistent_context=lambda *a, **k: context,
                connect_over_cdp=lambda *a, **k: SimpleNamespace(contexts=[context])))

        def __exit__(self, *args):
            close('driver')

    def inventory(*args, **kwargs):
        if 'inventory' in state.failures:
            raise state.failures['inventory']
        return state.run

    def details(*args, **kwargs):
        raise state.failures.get('capture', RuntimeError(PRIVATE))

    def export(run, output, **kwargs):
        state.exports += 1
        if 'export' in state.failures:
            raise state.failures['export']
        run['output_files'] = ['resume.xlsx']
        return output / 'resume.xlsx'

    monkeypatch.setattr(coretax, 'sync_playwright', Driver)
    monkeypatch.setattr(coretax, 'authenticate', lambda *a: None)
    monkeypatch.setattr(coretax, 'collect_inventory', inventory)
    monkeypatch.setattr(coretax, 'collect_details', details)
    monkeypatch.setattr(coretax, 'save_output', export)
    args = ['--npwp', state.run['npwp'], '--year', '2025', '--output', str(folder),
            '--non-interactive']
    def invoke(*extra):
        try:
            return coretax._main([*args, *extra])
        except KeyboardInterrupt:
            pytest.fail('CLI leaked interruption instead of returning exit 130')
    state.invoke = invoke
    state.folder, state.old, state.page = folder, old, page
    return state


def test_console_scope_summary_is_masked_but_private_scope_stays_literal(tmp_path, monkeypatch, capsys):
    import coretax

    run = scope_run()
    run['duration_seconds'] = 7
    # The output folder and workbook path embed the literal NPWP; the console
    # summary must mask every one of them while private artifacts stay literal.
    folder = tmp_path / f"{run['npwp']}_2025"
    folder.mkdir()
    workbook = folder / 'resume.xlsx'
    workbook.write_bytes(b'synthetic')
    run['output_files'] = ['resume.xlsx', f"SPT Masa {run['npwp']}_2025.xlsx"]
    monkeypatch.setattr(coretax, '_load_resume_run', lambda cli, args: (run, 'dom', folder))
    monkeypatch.setattr(coretax, '_validate_resume_scope',
                        lambda cli, args, run, folder: (run['npwp'], run['year']))
    monkeypatch.setattr(coretax, '_validate_reused_browser', lambda cli, args: None)
    # Returning None lets _main reach _print_cli_summary.
    monkeypatch.setattr(coretax, '_run_cli_capture', lambda *a, **k: (None, run, workbook))
    assert coretax._main(['--resume', str(folder), '--non-interactive']) == 0
    out = capsys.readouterr().out
    assert '0000000000000001' not in out and '*' * 16 in out
    assert str(folder) not in out
    assert 'Resume Excel:' in out and 'Checkpoints:' in out
    assert 'Duration: 7 seconds' in out
    assert run['npwp'] == '0000000000000001'


def test_fresh_console_summary_masks_paths_and_names(tmp_path, monkeypatch, capsys):
    import coretax

    run = scope_run()
    run['duration_seconds'] = 3
    folder = tmp_path / f"{run['npwp']}_2025_20260101-000000-000000"
    folder.mkdir()
    workbook = folder / 'resume.xlsx'
    workbook.write_bytes(b'synthetic')
    run['output_files'] = ['resume.xlsx', f"SPT Masa {run['npwp']}_2025.xlsx"]
    monkeypatch.setattr(coretax, '_prepare_fresh_run',
                        lambda cli, args: (run['npwp'], 2025, folder, run))
    monkeypatch.setattr(coretax, '_validate_reused_browser', lambda cli, args: None)
    monkeypatch.setattr(coretax, '_run_cli_capture', lambda *a, **k: (None, run, workbook))
    assert coretax._main(['--npwp', run['npwp'], '--year', '2025',
                          '--output', str(folder), '--non-interactive']) == 0
    out = capsys.readouterr().out
    assert '0000000000000001' not in out and '*' * 16 in out
    assert str(folder) not in out
    assert 'Resume Excel:' in out and 'Checkpoints:' in out


def test_from_json_console_output_masks_the_taxpayer_identifier(tmp_path, capsys):
    import coretax

    run = scope_run()
    folder = tmp_path / f"{run['npwp']}_2025"
    folder.mkdir()
    source = folder / 'run.json'
    import coretax_run_json
    with source.open('wb') as stream:
        coretax_run_json.write_run_json(stream, run)
    assert coretax._main(['--from-json', str(source)]) == 0
    out = capsys.readouterr().out
    assert '0000000000000001' not in out and '*' * 16 in out


@pytest.mark.parametrize('stop', [False, True])
def test_capture_failure_checkpoints_partial_without_retrying_export(cli, stop, capsys):
    if stop:
        cli.failures['capture'] = driver.CaptureCancelled(PRIVATE)
    assert cli.invoke() == (130 if stop else 1)
    out = capsys.readouterr()
    assert '0000000000000001' not in out.out and '*' * 16 in out.out
    saved = json.loads((cli.folder / 'run.json').read_bytes())
    assert saved['complete'] is False and saved['errors']
    assert saved['npwp'] == '0000000000000001' and saved['year'] == 2025
    assert cli.exports == 0
    assert cli.closed == ['page', 'context', 'driver']
    assert (cli.folder / 'resume.xlsx').read_bytes() == cli.workbook
    assert PRIVATE not in json.dumps(saved['errors']) + out.err


@pytest.mark.parametrize('kind', ['space', 'permission', 'replace'])
@pytest.mark.parametrize('stop', [False, True])
def test_failed_atomic_checkpoint_keeps_old_bytes_and_original_exit(cli, monkeypatch, kind, stop):
    import os
    if stop:
        cli.failures['capture'] = driver.CaptureCancelled(PRIVATE)
    original_open, original_replace = Path.open, os.replace

    def opening(path, mode='r', *args, **kwargs):
        if path.name.startswith('run.json.') and mode == 'xb' and kind != 'replace':
            raise OSError(errno.ENOSPC if kind == 'space' else errno.EACCES, PRIVATE)
        return original_open(path, mode, *args, **kwargs)

    def replacing(source, target):
        if Path(target) == cli.folder / 'run.json' and kind == 'replace':
            raise PermissionError(PRIVATE)
        return original_replace(source, target)

    monkeypatch.setattr(Path, 'open', opening)
    monkeypatch.setattr(os, 'replace', replacing)
    assert cli.invoke() == (130 if stop else 1)
    assert (cli.folder / 'run.json').read_bytes() == cli.old
    assert not list(cli.folder.glob('*.tmp'))
    assert cli.exports == 0
    assert cli.closed == ['page', 'context', 'driver']


def test_invalid_scope_never_replaces_last_checkpoint_or_publishes(cli):
    cli.run['npwp'] = 'invalid-synthetic-scope'
    assert cli.invoke() == 1
    assert (cli.folder / 'run.json').read_bytes() == cli.old
    assert cli.exports == 0


@pytest.mark.parametrize('conflict', ['checkpoint', 'workbook'])
def test_valid_existing_different_scope_is_preserved_after_export_refusal(cli, monkeypatch, tmp_path, conflict):
    import coretax
    previous = scope_run()
    previous['npwp'] = '0000000000000002'
    destination = tmp_path / 'other-scope'
    cli.real_export(previous, destination)
    if conflict == 'workbook':
        # A newer matching checkpoint must not conceal the old physical scope.
        (destination / 'run.json').write_text(json.dumps(scope_run()), encoding='utf-8')
    before = {path.name: path.read_bytes() for path in destination.iterdir()}
    monkeypatch.setattr(coretax, 'save_output', cli.real_export)
    monkeypatch.setattr(coretax, 'collect_details', lambda *a, **k: None)
    monkeypatch.setattr(coretax, 'collect_mpn', lambda *a, **k: None)
    assert cli.invoke('--output', str(destination)) == 1
    assert {path.name: path.read_bytes() for path in destination.iterdir()} == before


@pytest.mark.parametrize('stop', [False, True])
@pytest.mark.parametrize('failure', ['page', 'context', 'driver', 'all', 'closed-probe'])
def test_original_failure_survives_cleanup_errors_and_all_resources_are_attempted(cli, stop, failure):
    if stop:
        cli.failures['capture'] = driver.CaptureCancelled(PRIVATE)
    if failure == 'closed-probe':
        def broken():
            raise RuntimeError(PRIVATE)
        cli.page.is_closed = broken
    else:
        for kind in (['page', 'context', 'driver'] if failure == 'all' else [failure]):
            cli.failures[kind] = RuntimeError(PRIVATE)
    assert cli.invoke() == (130 if stop else 1)
    assert cli.closed == (['context', 'driver'] if failure == 'closed-probe'
                          else ['page', 'context', 'driver'])
    assert json.loads((cli.folder / 'run.json').read_bytes())['complete'] is False
    assert cli.exports == 0


def test_interrupt_during_cleanup_takes_precedence_over_capture_error(cli):
    cli.failures['page'] = KeyboardInterrupt(PRIVATE)
    assert cli.invoke() == 130
    assert cli.closed == ['page', 'context', 'driver']
    assert cli.exports == 0


def test_cleanup_interrupt_is_not_hidden_by_later_cleanup_failure(cli):
    cli.failures.update(page=KeyboardInterrupt(PRIVATE), context=PermissionError(PRIVATE),
                        driver=RuntimeError(PRIVATE))
    assert cli.invoke() == 130
    assert cli.closed == ['page', 'context', 'driver']
    assert cli.exports == 0


def test_interrupt_during_checkpoint_returns_stop_and_keeps_old_bytes(cli, monkeypatch):
    original = Path.open
    def opening(path, mode='r', *args, **kwargs):
        if path.name.startswith('run.json.') and mode == 'xb':
            raise KeyboardInterrupt(PRIVATE)
        return original(path, mode, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', opening)
    assert cli.invoke() == 130
    assert (cli.folder / 'run.json').read_bytes() == cli.old
    assert cli.exports == 0


def test_already_closed_page_is_not_closed_again(cli):
    cli.page.is_closed = lambda: True
    assert cli.invoke() == 1
    assert cli.closed == ['context', 'driver']
    assert cli.exports == 0


@pytest.mark.parametrize('stop', [False, True])
def test_scoped_selection_failure_preserves_acquired_inventory_checkpoint(cli, monkeypatch, stop):
    import coretax

    def fail_selection(*args, **kwargs):
        if stop:
            raise KeyboardInterrupt(PRIVATE)
        raise RuntimeError(PRIVATE)

    monkeypatch.setattr(coretax, '_select_cli_tax_scope', fail_selection)
    assert cli.invoke('--spt-only', 'ppn') == (130 if stop else 1)
    saved = json.loads((cli.folder / 'run.json').read_bytes())
    assert saved['complete'] is False and saved['errors']
    assert saved['npwp'] == '0000000000000001' and saved['year'] == 2025
    assert cli.exports == 0
    assert (cli.folder / 'resume.xlsx').read_bytes() == cli.workbook


@pytest.mark.parametrize('failure', ['startup', 'inventory'])
def test_failure_before_inventory_does_not_overwrite_old_checkpoint(cli, failure):
    cli.failures[failure] = RuntimeError(PRIVATE)
    assert cli.invoke() == 1
    assert (cli.folder / 'run.json').read_bytes() == cli.old
    assert cli.closed == (['driver'] if failure == 'startup' else ['page', 'context', 'driver'])
    assert cli.exports == 0


@pytest.mark.parametrize('error_type,exit_code', [(KeyboardInterrupt, 130), (RuntimeError, 1)])
def test_partially_acquired_driver_is_closed_when_enter_raises(cli, monkeypatch, error_type, exit_code):
    import coretax
    acquired = []
    class PartialDriver:
        def __enter__(self):
            acquired.append('transport')
            raise error_type(PRIVATE)

        def __exit__(self, *args):
            assert acquired == ['transport']
            acquired.clear()
            cli.closed.append('partial-driver')

    monkeypatch.setattr(coretax, 'sync_playwright', PartialDriver)
    assert cli.invoke() == exit_code
    assert acquired == []
    assert cli.closed == ['partial-driver']
    assert (cli.folder / 'run.json').read_bytes() == cli.old
    assert (cli.folder / 'resume.xlsx').read_bytes() == cli.workbook
    assert cli.exports == 0


def test_reused_browser_context_is_not_closed_by_cli(cli, tmp_path, monkeypatch):
    import coretax
    profile = tmp_path / 'dedicated-cdp-profile'
    profile.mkdir()
    (profile / 'DevToolsActivePort').write_text(
        '9235\n/devtools/browser/ABCDEF123456\n', encoding='ascii')

    def verified_context(browser, expected_profile):
        # This test isolates the cleanup contract. The CDP launch-identity
        # validator is covered independently in test_cli_cdp_reuse.py.
        assert expected_profile == profile.resolve()
        assert len(browser.contexts) == 1
        return browser.contexts[0]

    monkeypatch.setattr(coretax, 'validate_cdp_browser', verified_context)
    assert cli.invoke('--reuse-browser', 'http://127.0.0.1:9235',
                      '--profile', str(profile)) == 1
    assert cli.closed == ['page', 'driver']
    assert cli.exports == 0


def test_export_failure_is_not_retried_in_error_handler(cli, monkeypatch):
    import coretax
    cli.failures['export'] = OSError(errno.ENOSPC, PRIVATE)
    monkeypatch.setattr(coretax, 'collect_details', lambda *a, **k: None)
    monkeypatch.setattr(coretax, 'collect_mpn', lambda *a, **k: None)
    assert cli.invoke() == 1
    assert cli.exports == 1
    assert json.loads((cli.folder / 'run.json').read_bytes())['complete'] is False


def test_successful_body_with_cleanup_failure_is_not_reported_as_success(cli, monkeypatch):
    import coretax
    cli.failures['context'] = RuntimeError(PRIVATE)
    monkeypatch.setattr(coretax, 'collect_details', lambda *a, **k: None)
    monkeypatch.setattr(coretax, 'collect_mpn', lambda *a, **k: None)
    assert cli.invoke() == 1
    assert cli.exports == 1
    assert cli.closed == ['page', 'context', 'driver']
    assert json.loads((cli.folder / 'run.json').read_bytes())['complete'] is False


def test_safe_diagnostics_keep_original_failure_type_without_exception_content(cli, tmp_path, capsys):
    from spt_desktop import diagnostics
    cli.failures['context'] = PermissionError(PRIVATE)
    logs = tmp_path / 'logs'
    with diagnostics.session(logs, 'cli'):
        assert cli.invoke() == 1
    raw = ''.join(path.read_text(encoding='utf-8') for path in logs.rglob('*.jsonl'))
    assert 'RuntimeError' in raw and 'PermissionError' in raw
    assert PRIVATE not in raw + capsys.readouterr().err


@pytest.mark.parametrize(('failure_type', 'expected'), [
    ('interrupt', 130), ('portal', 3), ('safety', 1),
])
def test_collector_cleanup_failure_preserves_cli_terminal_outcome(cli, monkeypatch, tmp_path, failure_type, expected):
    import coretax
    from support_browser_protocol import SourcePage, run_fixture, write_checkpoint

    folder = tmp_path / 'collector'
    folder.mkdir()
    run = run_fixture()
    primary = {'interrupt': KeyboardInterrupt, 'portal': driver.PortalAccessBlocked,
               'safety': driver.JsonSafetyError}[failure_type](PRIVATE)
    write_checkpoint(folder, run['records'][0])
    checkpoint = folder / 'returns' / '0001.json'
    before = checkpoint.read_bytes()
    closed = []
    original_close = driver.ListObserver.close

    def reject(*args, **kwargs):
        raise primary

    def close(observer):
        closed.append('observer')
        original_close(observer)
        raise driver.PlaywrightError(PRIVATE)

    class Stack(driver.ExitStack):
        def close(self):
            closed.append('route')
            raise driver.PlaywrightError(PRIVATE)

    monkeypatch.setattr(driver, 'read_detail_checkpoint', reject)
    monkeypatch.setattr(driver.ListObserver, 'close', close)
    monkeypatch.setattr(driver, 'ExitStack', Stack)
    monkeypatch.setattr(coretax, 'collect_details', lambda *a, **k:
                        driver.collect_details(SourcePage(), run, folder))
    assert cli.invoke() == expected
    assert checkpoint.read_bytes() == before
    assert closed == ['observer', 'route']
    assert cli.closed == ['page', 'context', 'driver'] and cli.exports == 0
    assert json.loads((cli.folder / 'run.json').read_bytes())['complete'] is False


def test_language_mismatch_before_inventory_is_blocked_without_replacing_checkpoint(cli, capsys):
    cli.failures['inventory'] = driver.CoretaxLanguageMismatch()
    assert cli.invoke() == 3
    assert driver.CoretaxLanguageMismatch.public_message in capsys.readouterr().err
    assert cli.exports == 0
    assert (cli.folder / 'run.json').read_bytes() == cli.old
    assert (cli.folder / 'resume.xlsx').read_bytes() == cli.workbook
    assert cli.closed == ['page', 'context', 'driver']



@pytest.mark.parametrize('boundary,phase,expected_closed', [
    ('driver', 'cli_driver_startup', ['driver']),
    ('browser', 'cli_browser_startup', ['driver']),
    ('page', 'cli_page_startup', ['context', 'driver']),
    ('viewport', 'cli_page_startup', ['page', 'context', 'driver']),
])
def test_startup_diagnostics_isolate_failing_boundary(cli, monkeypatch, tmp_path, boundary, phase, expected_closed):
    import coretax
    from playwright.sync_api import Error
    from spt_desktop import diagnostics

    def fail(*args, **kwargs):
        raise Error('BrowserType.launch_persistent_context: Target page, context or browser has been closed\n' + PRIVATE)

    context = SimpleNamespace(new_page=fail if boundary == 'page' else lambda: cli.page,
                              close=lambda: cli.closed.append('context'))
    if boundary == 'viewport':
        cli.page.set_viewport_size = fail

    class Driver:
        def __enter__(self):
            if boundary == 'driver':
                fail()
            return SimpleNamespace(chromium=SimpleNamespace(
                launch_persistent_context=fail if boundary == 'browser' else lambda *a, **kw: context))

        def __exit__(self, *args):
            cli.closed.append('driver')

    monkeypatch.setattr(coretax, 'sync_playwright', Driver)
    logs = tmp_path / 'startup-log'
    with diagnostics.session(logs, 'cli') as log:
        assert cli.invoke() == 1
        assert log.flush()
    rows = [json.loads(line) for path in logs.rglob('*.jsonl')
            for line in path.read_text(encoding='utf-8').splitlines()]
    failed, = [r for r in rows if r['event'] == 'phase.failed']
    assert failed['phase'] == phase and failed['transport_failure'] == 'context_closed'
    assert cli.closed == expected_closed
    assert (cli.folder / 'run.json').read_bytes() == cli.old
    assert cli.exports == 0
    assert PRIVATE not in json.dumps(rows)
