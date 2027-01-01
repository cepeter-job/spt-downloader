"""CI must not turn an unknown change or a missing workload into a green check."""
import importlib.util
import copy
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def ci_module(name):
    path = ROOT / 'scripts' / (name + '.py')
    assert path.is_file(), 'Fail-closed CI routing is missing: ' + name
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ci_matrix_and_audit_use_the_promoted_production_version(monkeypatch, tmp_path):
    route = ci_module('ci_route')
    monkeypatch.setattr(route, 'changed_paths', lambda *_: ['spt_desktop/runtime.py'])
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'pull_request')
    monkeypatch.setenv('GITHUB_REF', 'refs/pull/12/merge')
    monkeypatch.setenv('PR_BASE_SHA', 'a' * 40)
    monkeypatch.setenv('GITHUB_SHA', 'b' * 40)
    target = tmp_path / 'github-output'
    monkeypatch.setenv('GITHUB_OUTPUT', str(target))
    route.main(['route'])
    data = dict(line.split('=', 1) for line in target.read_text().splitlines())
    assert data['production_python'] == '3.14.8'
    assert json.loads(data['python_matrix']) == {
        'include': [{'profile': 'production', 'python': '3.14.8'}]
    }
    assert data['windows_mode'] == 'twelve-shards'
    assert data['cache_mode'] == 'restore'
    assert json.loads(data['windows_matrix']) == {'include': [
        {'profile': 'production', 'python': '3.14.8', 'mode': f'shard-{i}', 'shard': f'{i}/12'}
        for i in range(12)
    ]}


@pytest.mark.parametrize('windows_mode,expected', [
    ('serial', [('serial', '')]),
    ('two-shards', [('shard-0', '0/2'), ('shard-1', '1/2')]),
    ('four-shards', [('shard-0', '0/4'), ('shard-1', '1/4'), ('shard-2', '2/4'), ('shard-3', '3/4')]),
    ('six-shards', [(f'shard-{i}', f'{i}/6') for i in range(6)]),
    ('eight-shards', [(f'shard-{i}', f'{i}/8') for i in range(8)]),
    ('twelve-shards', [(f'shard-{i}', f'{i}/12') for i in range(12)]),
])
@pytest.mark.parametrize('cache_mode', ['restore', 'cold'])
def test_dispatch_explicitly_selects_one_complete_windows_plan(windows_mode, expected, cache_mode):
    plan = ci_module('ci_route').execution_plan(
        'workflow_dispatch', {'production': '3.14.8'}, windows_mode, cache_mode)
    assert plan == {
        'windows_mode': windows_mode, 'cache_mode': cache_mode,
        'windows_matrix': {'include': [
            {'profile': 'production', 'python': '3.14.8', 'mode': mode, 'shard': shard}
            for mode, shard in expected
        ]},
    }


@pytest.mark.parametrize('event', ['pull_request', 'push', 'schedule'])
def test_automatic_events_use_twelve_shards_and_restore_caches(event):
    route = ci_module('ci_route')
    plan = route.execution_plan(event, {'production': '3.14.8'})
    assert plan['windows_mode'] == 'twelve-shards' and plan['cache_mode'] == 'restore'
    assert [entry['shard'] for entry in plan['windows_matrix']['include']] == [f'{i}/12' for i in range(12)]
    for windows_mode, cache_mode in [('serial', 'restore'), ('two-shards', 'cold'), ('serial', 'cold'),
                                     ('four-shards', 'restore'), ('six-shards', 'restore'),
                                     ('eight-shards', 'cold'), ('twelve-shards', 'cold')]:
        with pytest.raises(ValueError, match='dispatch'):
            route.execution_plan(event, {'production': '3.14.8'}, windows_mode, cache_mode)


@pytest.mark.parametrize('windows_mode,cache_mode', [
    ('shard-0', 'restore'), ('three-shards', 'restore'),
    ('serial', 'warm'), ('serial ', 'restore'), ('serial', 'cold '),
])
def test_unknown_dispatch_settings_fail_closed(windows_mode, cache_mode):
    with pytest.raises(ValueError):
        ci_module('ci_route').execution_plan(
            'workflow_dispatch', {'production': '3.14.8'}, windows_mode, cache_mode)


def test_dispatch_outputs_bind_full_validation_to_the_selected_matrix(monkeypatch, tmp_path):
    route = ci_module('ci_route')
    monkeypatch.setattr(route, 'changed_paths', lambda *_: ['README.md'])
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'workflow_dispatch')
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/synthetic-pilot')
    monkeypatch.setenv('WINDOWS_MODE_INPUT', 'two-shards')
    monkeypatch.setenv('CACHE_MODE_INPUT', 'cold')
    target = tmp_path / 'github-output'
    monkeypatch.setenv('GITHUB_OUTPUT', str(target))
    route.main(['route'])
    data = dict(line.split('=', 1) for line in target.read_text().splitlines())
    assert data['mode'] == 'full'
    assert data['windows_mode'] == 'two-shards' and data['cache_mode'] == 'cold'
    assert json.loads(data['windows_matrix']) == {'include': [
        {'profile': 'production', 'python': '3.14.8', 'mode': 'shard-0', 'shard': '0/2'},
        {'profile': 'production', 'python': '3.14.8', 'mode': 'shard-1', 'shard': '1/2'},
    ]}
    # An explicit serial dispatch stays available after the automatic default changes.
    serial_target = tmp_path / 'github-output-serial'
    monkeypatch.setenv('GITHUB_OUTPUT', str(serial_target))
    monkeypatch.setenv('WINDOWS_MODE_INPUT', 'serial')
    route.main(['route'])
    serial = dict(line.split('=', 1) for line in serial_target.read_text().splitlines())
    assert serial['mode'] == 'full'
    assert serial['windows_mode'] == 'serial' and serial['cache_mode'] == 'cold'
    assert json.loads(serial['windows_matrix']) == {'include': [
        {'profile': 'production', 'python': '3.14.8', 'mode': 'serial', 'shard': ''},
    ]}


@pytest.mark.parametrize('paths, expected', [
    (['README.md', 'docs/development.md'], 'docs'),
    (['AGENTS.md', 'docs/audit/notes.md'], 'docs'),
    (['docs/new-guide.md', 'coretax.py'], 'full'),
    (['docs/run.py'], 'full'),
    (['spt_desktop/README.md'], 'full'),
    (['LICENSE'], 'full'),
    (['.github/workflows/windows-build.yml'], 'full'),
    (['locks/runtime.txt'], 'full'),
    (['tests/new_test.py'], 'full'),
    ([], 'full'),
    (None, 'full'),
])
def test_only_known_documentation_changes_may_skip_execution(paths, expected):
    assert ci_module('ci_route').choose_mode('pull_request', paths, 'refs/pull/1/merge') == expected


def test_manual_dispatch_forces_full_validation_and_schedule_only_audits_main():
    route = ci_module('ci_route')
    plan = route.execution_plan('workflow_dispatch', {'production': '3.14.8'})
    assert plan['windows_mode'] == 'twelve-shards' and plan['cache_mode'] == 'restore'
    assert route.choose_mode('workflow_dispatch', ['README.md'], 'refs/heads/main') == 'full'
    assert route.choose_mode('schedule', None, 'refs/heads/main') == 'audit'
    with pytest.raises(ValueError, match='main'):
        route.choose_mode('schedule', None, 'refs/heads/retired')


def git(repository, *args):
    return subprocess.run(['git', '-C', str(repository), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def test_renaming_runtime_code_to_documentation_cannot_hide_deleted_code(tmp_path):
    git(tmp_path, 'init')
    git(tmp_path, 'config', 'user.name', 'Synthetic CI fixture')
    git(tmp_path, 'config', 'user.email', 'ci@example.invalid')
    source = tmp_path / 'worker.py'
    source.write_text('SYNTHETIC = True\n')
    git(tmp_path, 'add', '--', 'worker.py')
    git(tmp_path, 'commit', '-m', 'Synthetic base')
    base = git(tmp_path, 'rev-parse', 'HEAD')
    (tmp_path / 'docs').mkdir()
    source.rename(tmp_path / 'docs' / 'notes.md')
    git(tmp_path, 'add', '--all')
    git(tmp_path, 'commit', '-m', 'Synthetic rename')
    head = git(tmp_path, 'rev-parse', 'HEAD')
    route = ci_module('ci_route')
    paths = route.changed_paths(tmp_path, base, head)
    assert set(paths) == {'worker.py', 'docs/notes.md'}
    assert route.choose_mode('push', paths, 'refs/heads/main') == 'full'
    assert route.changed_paths(tmp_path, '0' * 40, head) is None
    assert route.changed_paths(tmp_path, 'f' * 40, head) is None


def needs_for(mode, event='pull_request', windows_mode='twelve-shards', cache_mode='restore'):
    needs = {name: {'result': 'skipped'} for name in
             ('route', 'portable', 'windows', 'package', 'dependency-audit', 'attest')}
    if windows_mode == 'serial':
        entries = [('serial', '')]
    elif windows_mode == 'two-shards':
        entries = [('shard-0', '0/2'), ('shard-1', '1/2')]
    else:
        count = {'four-shards': 4, 'six-shards': 6, 'eight-shards': 8, 'twelve-shards': 12}[windows_mode]
        entries = [(f'shard-{i}', f'{i}/{count}') for i in range(count)]
    needs['route'] = {'result': 'success', 'outputs': {
        'mode': mode, 'windows_mode': windows_mode, 'cache_mode': cache_mode,
        'python_matrix': json.dumps({'include': [{'profile': 'production', 'python': '3.14.8'}]}),
        'windows_matrix': json.dumps({'include': [
            {'profile': 'production', 'python': '3.14.8', 'mode': label, 'shard': shard}
            for label, shard in entries
        ]}),
    }}
    if mode == 'full':
        for name in ('portable', 'windows', 'package', 'dependency-audit'):
            needs[name]['result'] = 'success'
        if event == 'push':
            needs['attest']['result'] = 'success'
    elif mode == 'audit':
        needs['dependency-audit']['result'] = 'success'
    return needs


@pytest.mark.parametrize('mode,event,ref', [
    ('docs', 'pull_request', 'refs/pull/1/merge'),
    ('full', 'pull_request', 'refs/pull/1/merge'),
    ('full', 'push', 'refs/heads/main'),
    ('full', 'workflow_dispatch', 'refs/heads/main'),
    ('audit', 'schedule', 'refs/heads/main'),
])
def test_aggregate_accepts_only_the_workloads_required_by_the_actual_event(mode, event, ref):
    ci_module('ci_route').validate_needs(needs_for(mode, event), event, ref)


@pytest.mark.parametrize('result', ['failure', 'cancelled', 'skipped', ''])
def test_full_run_never_accepts_unsuccessful_or_missing_workloads(result):
    route = ci_module('ci_route')
    for name in ('route', 'portable', 'windows', 'package', 'dependency-audit'):
        needs = needs_for('full')
        needs[name]['result'] = result
        with pytest.raises(ValueError):
            route.validate_needs(needs, 'pull_request', 'refs/pull/1/merge')
    needs = needs_for('full')
    del needs['windows']
    with pytest.raises(ValueError):
        route.validate_needs(needs, 'pull_request', 'refs/pull/1/merge')


def test_aggregate_rejects_forged_routing_and_unattested_main_artifacts():
    route = ci_module('ci_route')
    for mode, event in [('docs', 'workflow_dispatch'), ('audit', 'pull_request'), ('unknown', 'push')]:
        with pytest.raises(ValueError):
            route.validate_needs(needs_for(mode), event, 'refs/heads/main')
    needs = needs_for('full', 'push')
    needs['attest']['result'] = 'skipped'
    with pytest.raises(ValueError, match='attest'):
        route.validate_needs(needs, 'push', 'refs/heads/main')
    for event, mode, ref in [('pull_request', 'full', 'refs/pull/1/merge'),
                             ('push', 'full', 'refs/heads/main'),
                             ('schedule', 'audit', 'refs/heads/main')]:
        for windows_mode, cache_mode in [('serial', 'restore'), ('two-shards', 'cold'),
                                         ('four-shards', 'restore'), ('six-shards', 'restore'),
                                         ('eight-shards', 'cold'), ('twelve-shards', 'cold')]:
            forged = needs_for(mode, event, windows_mode, cache_mode)
            with pytest.raises(ValueError, match='dispatch'):
                route.validate_needs(forged, event, ref)


def test_dispatch_aggregate_requires_the_complete_declared_shard_plan():
    route = ci_module('ci_route')
    route.validate_needs(needs_for('full', 'workflow_dispatch', 'serial'),
                         'workflow_dispatch', 'refs/heads/synthetic-pilot')
    for mode in ('four-shards', 'six-shards', 'eight-shards', 'twelve-shards'):
        route.validate_needs(needs_for('full', 'workflow_dispatch', mode),
                             'workflow_dispatch', 'refs/heads/synthetic-pilot')
    needs = needs_for('full', 'workflow_dispatch', 'two-shards', 'cold')
    route.validate_needs(needs, 'workflow_dispatch', 'refs/heads/synthetic-pilot')
    for replacement in [
        {'include': [{'profile': 'production', 'python': '3.14.8', 'mode': 'shard-0', 'shard': '0/2'}]},
        {'include': [
            {'profile': 'production', 'python': '3.14.8', 'mode': 'shard-0', 'shard': '0/2'},
            {'profile': 'production', 'python': '3.14.8', 'mode': 'shard-1', 'shard': '0/2'},
        ]},
        {'include': [{'profile': 'production', 'python': '3.14.8', 'mode': 'serial', 'shard': ''}]},
    ]:
        damaged = copy.deepcopy(needs)
        damaged['route']['outputs']['windows_matrix'] = json.dumps(replacement)
        with pytest.raises(ValueError):
            route.validate_needs(damaged, 'workflow_dispatch', 'refs/heads/synthetic-pilot')
    for key in ('windows_mode', 'cache_mode', 'windows_matrix', 'python_matrix'):
        damaged = copy.deepcopy(needs)
        del damaged['route']['outputs'][key]
        with pytest.raises(ValueError):
            route.validate_needs(damaged, 'workflow_dispatch', 'refs/heads/synthetic-pilot')
    for result in ('failure', 'cancelled', 'skipped'):
        damaged = copy.deepcopy(needs)
        damaged['windows']['result'] = result
        with pytest.raises(ValueError):
            route.validate_needs(damaged, 'workflow_dispatch', 'refs/heads/synthetic-pilot')
    with pytest.raises(ValueError, match='dispatch'):
        route.validate_needs(needs, 'pull_request', 'refs/pull/1/merge')


@pytest.mark.parametrize('event,ref', [
    ('pull_request', 'refs/pull/1/merge'),
    ('push', 'refs/heads/main'),
])
def test_automatic_gate_rejects_missing_duplicate_or_four_shard_matrix(event, ref):
    route = ci_module('ci_route')
    needs = needs_for('full', event)
    matrix = json.loads(needs['route']['outputs']['windows_matrix'])
    entries = matrix['include']
    assert len(entries) == 12
    for replacement in (entries[:-1], entries[:-1] + [entries[0]], [
        {'profile': 'production', 'python': '3.14.8', 'mode': f'shard-{i}', 'shard': f'{i}/4'}
        for i in range(4)
    ]):
        damaged = copy.deepcopy(needs)
        damaged['route']['outputs']['windows_matrix'] = json.dumps({'include': replacement})
        with pytest.raises(ValueError, match='complete execution plan'):
            route.validate_needs(damaged, event, ref)
    with pytest.raises(ValueError, match='dispatch'):
        route.validate_needs(needs_for('full', event, 'four-shards'), event, ref)


def test_unknown_tests_are_routed_to_windows_and_never_dropped():
    routing = ci_module('ci_tests')
    nodes = ['tests/test_exporter.py::test_literal',
             'tests/test_browser.py::test_local_html',
             'tests/test_qt_desktop.py::test_overwrite_escape_keeps_files_and_timer_running',
             'tests/test_desktop_gui.py::test_stale_malformed_and_false_success_events_are_rejected',
             'tests/test_new_platform_boundary.py::test_new_behavior']
    assert [routing.workload_for(node) for node in nodes] == [
        'portable', 'windows', 'windows', 'portable', 'windows']


def test_complexity_ratchet_is_registered_in_the_portable_workload():
    routing = ci_module('ci_tests')
    assert 'tests/test_complexity_ratchet.py' in routing.PORTABLE_FILES
    assert routing.workload_for(
        'tests/test_complexity_ratchet.py::test_no_new_or_more_complex_c901_function'
    ) == 'portable'


def test_windows_executes_every_test_including_the_portable_subset(tmp_path):
    fixture = tmp_path / 'tests'
    fixture.mkdir()
    for name in ('test_exporter.py', 'test_new_platform_boundary.py'):
        (fixture / name).write_text('def test_synthetic():\n    assert 3 + 4 == 7\n')
    plugin = ROOT / 'scripts' / 'ci_tests.py'
    assert plugin.is_file(), 'The workload collector is missing'
    # Load the actual CI plugin while keeping the fixture inventory separate.
    (tmp_path / 'conftest.py').write_text(plugin.read_text())
    inventories = []
    for workload in ('portable', 'windows'):
        manifest = tmp_path / (workload + '.json')
        result = subprocess.run([
            sys.executable, '-m', 'pytest', 'tests', '-q', '--ci-workload', workload,
            '--ci-manifest', str(manifest), '--basetemp', str(tmp_path / ('temp-' + workload)),
        ], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert ('1 passed' if workload == 'portable' else '2 passed') in result.stdout
        inventories.append(json.loads(manifest.read_text()))
    assert set(inventories[0]['all']) == set(inventories[1]['all'])
    first, second = (set(entry['selected']) for entry in inventories)
    assert first < second
    assert second == set(inventories[0]['all'])


def test_inventory_check_rejects_incomplete_windows_tests_and_mixed_commit_evidence():
    module = ci_module('ci_tests')
    assert hasattr(module, 'check_inventories'), 'Cross-runner collection validation is missing'
    all_nodes = ['tests/test_exporter.py::test_synthetic', 'tests/test_new.py::test_synthetic']
    portable = {'all': all_nodes, 'selected': all_nodes[:1], 'workload': 'portable',
                'python': '3.14.8', 'commit': 'a' * 40, 'platform': 'linux',
                'run_id': '123', 'run_attempt': '1', 'exitstatus': 0}
    windows = dict(portable, selected=all_nodes, workload='windows', platform='win32')
    for report in (portable, windows):
        report['outcomes'] = {
            node: {phase: ['passed'] for phase in ('setup', 'call', 'teardown')}
            for node in report['selected']}
    assert module.check_inventories(portable, windows, '3.14.8', 'a' * 40,
                                    run_id='123', run_attempt='1') == 2
    for key, value in [('selected', []), ('selected', all_nodes[1:]), ('all', all_nodes[1:]),
                       ('commit', 'b' * 40), ('python', '3.11.17'), ('platform', 'linux'),
                       ('run_id', '124'), ('run_attempt', '2'), ('exitstatus', 1)]:
        damaged = copy.deepcopy(windows)
        damaged[key] = value
        with pytest.raises(ValueError):
            module.check_inventories(portable, damaged, '3.14.8', 'a' * 40,
                                     run_id='123', run_attempt='1')


def test_documentation_push_cannot_cancel_or_replace_an_unfinished_main_code_build():
    from support_workflows import load_workflow, _expression

    workflow = load_workflow(ROOT / '.github/workflows/windows-build.yml')
    concurrency = workflow['concurrency']
    # A main push needs its own run identity, including when another main push
    # is still pending. Turning cancellation off alone preserves only one slot.
    assert _expression(concurrency['group']) == _expression(
        "windows-build-${{ github.event_name }}-${{ github.event_name == 'pull_request' "
        "&& github.event.pull_request.number || github.run_id }}")
    assert _expression(concurrency['cancel-in-progress']) == "github.event_name=='pull_request'"


def _curl_tokens(script):
    import shlex
    from support_workflows import _logical_lines

    commands = [shlex.split(line) for line in _logical_lines({'run': script})]
    matches = [words for words in commands if words and words[0] == 'curl']
    assert len(matches) == 1, 'Expected one curl invocation'
    return matches[0]


def _assert_curl_enforces_https(script):
    words = _curl_tokens(script)
    values = {}
    for index, word in enumerate(words):
        if word in ('--proto', '--proto-redir'):
            assert index + 1 < len(words), f'{word} requires a value'
            values.setdefault(word, []).append(words[index + 1])
    assert values.get('--proto') == ['=https'], 'curl --proto must enforce HTTPS'
    assert values.get('--proto-redir') == ['=https'], 'curl --proto-redir must enforce HTTPS'
    return words


def test_actionlint_download_enforces_https_and_checks_archive_before_extraction():
    from support_workflows import load_workflow

    route = load_workflow(ROOT / '.github/workflows/windows-build.yml')['jobs']['route']
    download, = [step['run'] for step in route['steps'] if step.get('name') ==
                 'Validate Actions syntax with verified actionlint']
    assert _assert_curl_enforces_https(download)[0] == 'curl'
    assert download.index('curl ') < download.index('sha256sum --check') < download.index('tar ')


def test_actionlint_download_https_check_parses_shell_tokens_and_rejects_unsafe_flags():
    template = 'curl --proto {} --proto-redir {} --fail https://example.invalid/actionlint.tar.gz'
    for proto, redirect in (('"=https"', '"=https"'), ("'=https'", "'=https'"),
                            ('=https', '=https')):
        assert _assert_curl_enforces_https(template.format(proto, redirect))[0] == 'curl'
    rejected = [
        'curl --proto "=https" --fail https://example.invalid/actionlint.tar.gz',
        'curl --proto-redir "=https" --fail https://example.invalid/actionlint.tar.gz',
        template.format('"=http"', '"=https"'),
        template.format('"=https"', '"=http"'),
        'curl --proto "=https" --proto "=http" --proto-redir "=https" --fail https://example.invalid/actionlint.tar.gz',
    ]
    for script in rejected:
        with pytest.raises(AssertionError):
            _assert_curl_enforces_https(script)


def _runtime_uv_pin():
    # Inspect the literal without importing platform-specific product modules.
    import ast

    tree = ast.parse((ROOT / 'spt_desktop/runtime.py').read_text(encoding='utf-8'))
    pins = [node.value for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == 'UV_VERSION'
                    for target in node.targets)]
    assert len(pins) == 1 and isinstance(pins[0], ast.Constant)
    assert isinstance(pins[0].value, str)
    return pins[0].value


def test_build_uv_pin_matches_runtime_and_hashed_lock():
    pin = _runtime_uv_pin()
    expected = 'uv==' + pin
    for relative in ('requirements-build.txt', 'locks/build.txt'):
        lines = (ROOT / relative).read_text(encoding='utf-8').splitlines()
        pins = [line.split()[0] for line in lines if line.startswith('uv==')]
        assert pins == [expected], f'{relative} must match the application uv pin'
    # setup.cmd gates CLI setup on the exact pin in three literals (missing-binary
    # message, PowerShell version check, guidance message). It drifted to 0.13.7
    # while runtime stayed 0.13.16 until #510, so assert every uv literal matches.
    # Match only uv-context literals so the CPython pin in the same file is ignored.
    setup_text = (ROOT / 'setup.cmd').read_text(encoding='utf-8')
    literals = (re.findall(r'uv (\d+\.\d+\.\d+)', setup_text)
                + re.findall(r"-ne '(\d+\.\d+\.\d+)'", setup_text))
    assert literals == [pin, pin, pin], (
        f'setup.cmd uv literals {literals} must all match the application uv pin {pin!r}')


def test_every_uv_bootstrap_checks_the_reviewed_platform_archive_bytes():
    from support_workflows import load_workflow

    # Official uv 0.14.0 release asset digests, recorded independently of the
    # setup action's remotely resolved release manifest:
    # https://github.com/astral-sh/uv/releases/tag/0.14.0
    assert _runtime_uv_pin() == '0.14.0'
    reviewed = {
        'ubuntu-24.04': '5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9',
        'windows-2022': '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f',
    }
    checked = 0
    for path in sorted((ROOT / '.github/workflows').glob('*.yml')):
        for job_id, job in load_workflow(path)['jobs'].items():
            for step in job.get('steps', []):
                if step.get('uses', '').startswith('astral-sh/setup-uv@'):
                    location = f'{path.name} job {job_id}'
                    assert step['with']['version'] == _runtime_uv_pin(), (
                        f'{location} must bootstrap uv {_runtime_uv_pin()!r}, '
                        f"got {step['with']['version']!r}")
                    assert step['with'].get('checksum') == reviewed[job['runs-on']], (
                        f'{location} bootstrap uv must fail if its reviewed archive bytes change')
                    checked += 1
    assert checked >= 5
