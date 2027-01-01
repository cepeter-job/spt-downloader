"""Parsed workflow contracts; actionlint remains the authority for Actions syntax."""
import json
import re
import shlex
from pathlib import Path

import yaml


class _WorkflowLoader(yaml.SafeLoader):
    # Actions uses the key `on`; YAML 1.1's yes/no/on/off booleans must not rename it.
    yaml_implicit_resolvers = {
        initial: [(tag, pattern) for tag, pattern in rules if tag != 'tag:yaml.org,2002:bool']
        for initial, rules in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in result:
                raise ValueError(f'Duplicate workflow key: {key}')
            result[key] = self.construct_object(value_node, deep=deep)
        return result


_WorkflowLoader.add_implicit_resolver(
    'tag:yaml.org,2002:bool', re.compile(r'^(?:true|false|True|False|TRUE|FALSE)$'), list('tTfF'))


def load_workflow(path):
    value = yaml.load(Path(path).read_text(encoding='utf-8'), Loader=_WorkflowLoader)
    assert isinstance(value, dict) and isinstance(value.get('jobs'), dict), 'Workflow must define jobs'
    return value


def _expression(value):
    assert isinstance(value, str), 'Expected an Actions expression'
    value = value.strip()
    if value.startswith('${{') and value.endswith('}}'):
        value = value[3:-2].strip()
    # Whitespace inside a quoted literal is semantically significant.
    return re.sub(r'''('[^']*(?:''[^']*)*'|"[^"]*")|(\s+)''',
                  lambda match: match.group(1) or '', value)


def _needs(job):
    value = job.get('needs', [])
    if isinstance(value, str):
        value = [value]
    assert isinstance(value, list) and len(value) == len(set(value))
    return set(value)


def _logical_lines(step):
    lines, pending = [], ''
    for physical in step.get('run', '').splitlines():
        line = physical.strip()
        if not line or line.startswith('#'):
            continue
        if line.endswith(('\\', '`')):
            pending += line[:-1] + ' '
            continue
        lines.append(pending + line)
        pending = ''
    assert not pending, 'Unfinished shell continuation'
    return lines


def _words(line):
    lexer = shlex.shlex(line, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ''  # Windows separators remain literal; continuations are joined above.
    return list(lexer)


def _commands(step):
    # Only tokenize real Python starts, not arbitrary Bash/PowerShell statements.
    result = []
    for line in _logical_lines(step):
        prefix = line.split()
        if prefix and prefix[0] == '&':
            prefix = prefix[1:]
        if not prefix or not re.search(r'(?:^|/|\\)python(?:\d+(?:\.\d+)*)?(?:\.exe)?$', prefix[0]):
            continue
        words = _words(line)
        if words[0] == '&':
            words = words[1:]
        result.append(words[1:])
    return result


def _single_command(step):
    lines = _logical_lines(step)
    assert len(lines) == 1, 'Critical command must execute directly, without surrounding control flow'
    unquoted = re.sub(r'''('[^']*'|"[^"]*")''', '', lines[0]).lstrip('&').strip()
    assert not any(operator in unquoted for operator in (';', '|', '&')), 'Critical failure cannot be masked'
    commands = _commands(step)
    assert len(commands) == 1, 'Critical step must execute one Python command'
    return commands[0]


def _array_arguments(step, name):
    # Parse only quoted argv elements, not arbitrary PowerShell expressions.
    lines = _logical_lines(step)
    assert lines and _expression(lines[0]) == f'${name}=@('
    end = next((i for i, line in enumerate(lines) if line == ')'), None)
    assert end is not None
    source = ' '.join(lines[1:end])
    arguments, position = [], 0
    for match in re.finditer(r''' '([^']*)'|"([^"]*)" '''.strip(), source):
        assert not source[position:match.start()].strip(' ,\t'), 'Unsupported argument-array expression'
        arguments.append(match.group(1) if match.group(1) is not None else match.group(2))
        position = match.end()
    assert not source[position:].strip(' ,\t')
    return arguments, '\n'.join(lines[end + 1:])


def _windows_arguments(step):
    arguments, tail = _array_arguments(step, 'pytestArgs')
    expected = """if ($env:CI_SHARD) {
        $pytestArgs += @('--ci-shard', "$env:CI_SHARD")
    }
    & .venv/Scripts/python.exe @pytestArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }"""
    assert _expression(tail) == _expression(expected), 'Windows must execute its bound shard argv and preserve failures'
    assert _expression(step['env']['CI_SHARD']) == 'matrix.shard'
    assert arguments[:4] == ['-m', 'coverage', 'run', '--rcfile=.coveragerc']
    assert step['env']['COVERAGE_FILE'] == '${{ runner.temp }}/.coverage.${{ matrix.mode }}'
    return arguments[4:]


def _portable_arguments(step):
    arguments = _single_command(step)
    # Instrumentasi tidak boleh mengganti seleksi tes atau menutupi exit pytest.
    assert arguments[:4] == ['-m', 'coverage', 'run', '--rcfile=.coveragerc']
    return arguments[4:]


def _inventory_command(step):
    # Keep the reviewed control flow fail-closed without pretending to interpret PowerShell.
    expected = """$inventoryArgs = @(
        '-m', 'scripts.ci_tests', "$env:RUNNER_TEMP/inventory-portable/test-inventory.json"
    )
    if ($env:WINDOWS_MODE -eq 'serial') {
        $inventoryArgs += @("$env:RUNNER_TEMP/inventory-windows-serial/test-inventory.json")
    } elseif ($env:WINDOWS_MODE -eq 'two-shards') {
        $inventoryArgs += @(
            "$env:RUNNER_TEMP/inventory-windows-shard-0/test-inventory.json",
            "$env:RUNNER_TEMP/inventory-windows-shard-1/test-inventory.json"
        )
    } elseif ($env:WINDOWS_MODE -eq 'four-shards') {
        $inventoryArgs += @(
            "$env:RUNNER_TEMP/inventory-windows-shard-0/test-inventory.json",
            "$env:RUNNER_TEMP/inventory-windows-shard-1/test-inventory.json",
            "$env:RUNNER_TEMP/inventory-windows-shard-2/test-inventory.json",
            "$env:RUNNER_TEMP/inventory-windows-shard-3/test-inventory.json"
        )
    } elseif ($env:WINDOWS_MODE -eq 'six-shards') {
      $inventoryArgs += @(
        "$env:RUNNER_TEMP/inventory-windows-shard-0/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-1/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-2/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-3/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-4/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-5/test-inventory.json"
      )
    } elseif ($env:WINDOWS_MODE -eq 'eight-shards') {
      $inventoryArgs += @(
        "$env:RUNNER_TEMP/inventory-windows-shard-0/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-1/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-2/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-3/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-4/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-5/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-6/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-7/test-inventory.json"
      )
    } elseif ($env:WINDOWS_MODE -eq 'twelve-shards') {
      $inventoryArgs += @(
        "$env:RUNNER_TEMP/inventory-windows-shard-0/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-1/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-2/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-3/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-4/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-5/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-6/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-7/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-8/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-9/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-10/test-inventory.json",
        "$env:RUNNER_TEMP/inventory-windows-shard-11/test-inventory.json"
      )
    } else {
        throw 'Unknown Windows execution mode.'
    }
    $inventoryArgs += @(
        '--python-version', "$env:PYTHON_VERSION", '--commit', "$env:GITHUB_SHA",
        '--run-id', "$env:GITHUB_RUN_ID", '--run-attempt', "$env:GITHUB_RUN_ATTEMPT",
        '--windows-mode', "$env:WINDOWS_MODE",
        '--producer-manifest', "$env:RUNNER_TEMP/producer-attempts.json"
    )
    & .venv/Scripts/python.exe @inventoryArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }"""
    assert _expression('\n'.join(_logical_lines(step))) == _expression(expected), 'Coverage must verify all original shard manifests from this run before building'


def _complete_pytest_arguments(arguments, workload):
    """A matching inventory must not certify collect-only or a common filtered subset."""
    assert arguments[:3] == ['-m', 'pytest', 'tests']
    temporary = '$RUNNER_TEMP' if workload == 'portable' else '$env:RUNNER_TEMP'
    suffix = workload
    values = {
        '-p': {'scripts.ci_tests'}, '--ci-workload': {workload},
        '--basetemp': {temporary + '/spt-pytest-' + suffix},
        '--ci-manifest': {temporary + '/test-inventory.json'},
        '--junitxml': {temporary + '/test-results.xml'},
        '-o': {'junit_logging=no', 'junit_log_passing_tests=false'},
    }
    flags = {'-q', '--durations=10' if workload == 'portable' else '--durations=30'}
    seen, index = set(), 3
    while index < len(arguments):
        option = arguments[index]
        if option in flags:
            key = (option,)
            index += 1
        else:
            assert option in values and index + 1 < len(arguments), 'Pytest selection or unsupported execution option is forbidden'
            value = arguments[index + 1]
            assert value in values[option], 'Pytest option is not bound to the reviewed full-suite invocation'
            key = (option, value)
            index += 2
        assert key not in seen, 'Duplicate pytest option'
        seen.add(key)
    expected = {(flag,) for flag in flags} | {
        (option, value) for option, allowed in values.items() for value in allowed}
    assert seen == expected, 'Complete pytest invocation is missing required evidence options'


def _runs(step, *prefix):
    return any(command[:len(prefix)] == list(prefix) for command in _commands(step))


def _desktop_build(step, *, replay=False):
    return any(command[0] == 'build_desktop.py' and ('--replay-report' in command[1:]) == replay
               for command in _commands(step) if command)


def _action(step, name):
    return step.get('uses', '').split('@', 1)[0] == name


def _one(steps, condition):
    matches = [(index, step) for index, step in enumerate(steps) if condition(step)]
    assert len(matches) == 1, f'Expected one matching step, found {len(matches)}'
    return matches[0]


def _success_only(step, condition=None):
    assert step.get('continue-on-error', False) is False, 'Failure must propagate'
    if condition is not None:
        assert _expression(step.get('if')) == _expression(condition), 'Critical step has the wrong execution condition'
    elif 'if' in step:
        assert _expression(step['if']) == 'success()', 'Critical step cannot bypass prior failure'


def _permissions(document, overrides=None):
    default = {'contents': 'read'}
    assert document.get('permissions') == default
    for name, job in document['jobs'].items():
        expected = (overrides or {}).get(name, default)
        assert job.get('permissions', document['permissions']) == expected, name
        assert job.get('continue-on-error', False) is False, name
        for step in job.get('steps', []):
            if 'uses' in step:
                assert re.fullmatch(r'[^@]+@[0-9a-f]{40}', step['uses']), 'Action must be SHA-pinned'
            if _action(step, 'actions/checkout'):
                assert step.get('with', {}).get('persist-credentials') is False
            if _action(step, 'actions/upload-artifact'):
                assert step['with']['name'].endswith('-attempt${{ github.run_attempt }}')
                assert step['with'].get('overwrite', False) is False, 'Previous attempt evidence must be retained'
            if _action(step, 'actions/download-artifact') and 'name' in step.get('with', {}):
                name_value = step['with']['name']
                if name == 'package' and name_value.startswith(
                        ('test-inventory-', 'windows-coverage-')):
                    # Exact producer-specific expression is additionally checked
                    # by validate_production/validate_windows_coverage below.
                    assert 'steps.producer-attempts.outputs.' in name_value
                    assert name_value.endswith('_attempt }}')
                else:
                    assert name_value.endswith('-attempt${{ github.run_attempt }}')


def validate_production(document):
    jobs = document['jobs']
    triggers = document['on']
    assert set(triggers) == {'push', 'pull_request', 'workflow_dispatch', 'schedule'}
    for event in ('push', 'pull_request'):
        assert triggers[event]['branches'] == ['main']
        assert not {'paths', 'paths-ignore'} & triggers[event].keys()
    inputs = triggers['workflow_dispatch']['inputs']
    assert set(inputs) == {'windows_mode', 'cache_mode'}
    for name, default, options in (
            ('windows_mode', 'twelve-shards', ['serial', 'two-shards', 'four-shards', 'six-shards', 'eight-shards', 'twelve-shards']),
            ('cache_mode', 'restore', ['restore', 'cold'])):
        assert inputs[name]['type'] == 'choice' and inputs[name]['default'] == default
        assert inputs[name]['options'] == options
    assert _expression(document['concurrency']['group']) == _expression(
        "windows-build-${{ github.event_name }}-${{ github.event_name == 'pull_request' && github.event.pull_request.number || github.run_id }}")
    assert _expression(document['concurrency']['cancel-in-progress']) == "github.event_name=='pull_request'"
    _permissions(document, {
        # Packaging polls only the current run's exact uploaded artifact ID
        # before strict download and digest verification. No write permission.
        'package': {'contents': 'read', 'actions': 'read'},
        'attest': {'contents': 'read', 'id-token': 'write', 'attestations': 'write'},
        'cleanup': {'contents': 'write', 'pull-requests': 'read'},
    })
    assert 'secrets.' not in json.dumps(document) and 'coretax.intranet' not in json.dumps(document)
    route = jobs['route']
    for name in ('mode', 'python_matrix', 'production_python', 'windows_mode', 'cache_mode', 'windows_matrix'):
        assert _expression(route['outputs'][name]) == f'steps.route.outputs.{name}'
    _, route_step = _one(route['steps'], lambda s: s.get('id') == 'route')
    assert _single_command(route_step) == ['-m', 'scripts.ci_route', 'route']
    assert _expression(route_step['env']['WINDOWS_MODE_INPUT']) == 'inputs.windows_mode'
    assert _expression(route_step['env']['CACHE_MODE_INPUT']) == 'inputs.cache_mode'
    for name in ('portable', 'windows', 'dependency-audit', 'package'):
        _, uv = _one(jobs[name]['steps'], lambda s: _action(s, 'astral-sh/setup-uv'))
        assert _expression(uv['with']['restore-cache']) == "needs.route.outputs.cache_mode!='cold'"
        save = "github.event_name=='push'&&github.ref=='refs/heads/main'"
        if name == 'windows':
            save += "&&(matrix.mode=='serial'||matrix.mode=='shard-0')"
        assert _expression(uv['with']['save-cache']) == save
    package, aggregate = jobs['package'], jobs['validate']
    assert _needs(package) == {'route', 'portable', 'windows', 'dependency-audit'}
    assert _expression(package['if']) == "needs.route.outputs.mode=='full'"
    assert _needs(aggregate) == {'route', 'portable', 'windows', 'dependency-audit', 'package', 'attest'}
    assert aggregate['name'] == 'Windows tests and dependency audit'
    assert _expression(aggregate['if']) == 'always()'
    _, gate = _one(aggregate['steps'], lambda step: _runs(step, '-m', 'scripts.ci_route', 'gate'))
    assert _expression(gate['env']['CI_NEEDS']) == 'toJSON(needs)'
    _success_only(gate)
    _single_command(gate)
    assert _needs(jobs['attest']) == {'route', 'package'}
    assert _expression(jobs['attest']['if']) == (
        "github.event_name=='push'&&github.ref=='refs/heads/main'&&needs.route.outputs.mode=='full'")
    assert _needs(jobs['cleanup']) == {'route', 'validate'}
    assert _expression(jobs['cleanup']['if']) == (
        "!cancelled()&&github.event_name=='push'&&github.ref=='refs/heads/main'"
        "&&needs.route.result=='success'&&needs.validate.result=='success'")

    steps = package['steps']
    resolver_i, resolver = _one(steps, lambda s: s.get('id') == 'producer-attempts')
    _success_only(resolver)
    assert resolver['env'] == {
        'GH_TOKEN': '${{ github.token }}',
        'SOURCE_HEAD_SHA': '${{ github.event.pull_request.head.sha || github.sha }}'}
    assert _single_command(resolver) == [
        '-m', 'scripts.ci_attempts', '--repository', '$env:GITHUB_REPOSITORY',
        '--run-id', '$env:GITHUB_RUN_ID', '--commit', '$env:GITHUB_SHA',
        '--head-sha', '$env:SOURCE_HEAD_SHA',
        '--current-attempt', '$env:GITHUB_RUN_ATTEMPT',
        '--python-version', '$env:PYTHON_VERSION', '--mode', '$env:WINDOWS_MODE',
        '--output', '$env:RUNNER_TEMP/producer-attempts.json',
        '--github-output', '$env:GITHUB_OUTPUT']
    all_downloads = [(i, s) for i, s in enumerate(steps)
                     if _action(s, 'actions/download-artifact') and 'name' in s.get('with', {})]
    downloads = [(i, s) for i, s in all_downloads
                 if s['with']['name'].startswith('test-inventory-')]
    expected_downloads = {
        'portable': None,
        'windows-serial': "needs.route.outputs.windows_mode == 'serial'",
        'windows-shard-0': "needs.route.outputs.windows_mode == 'two-shards' || needs.route.outputs.windows_mode == 'four-shards' || needs.route.outputs.windows_mode == 'six-shards' || needs.route.outputs.windows_mode == 'eight-shards' || needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-1': "needs.route.outputs.windows_mode == 'two-shards' || needs.route.outputs.windows_mode == 'four-shards' || needs.route.outputs.windows_mode == 'six-shards' || needs.route.outputs.windows_mode == 'eight-shards' || needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-2': "needs.route.outputs.windows_mode == 'four-shards' || needs.route.outputs.windows_mode == 'six-shards' || needs.route.outputs.windows_mode == 'eight-shards' || needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-3': "needs.route.outputs.windows_mode == 'four-shards' || needs.route.outputs.windows_mode == 'six-shards' || needs.route.outputs.windows_mode == 'eight-shards' || needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-4': "needs.route.outputs.windows_mode == 'six-shards' || needs.route.outputs.windows_mode == 'eight-shards' || needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-5': "needs.route.outputs.windows_mode == 'six-shards' || needs.route.outputs.windows_mode == 'eight-shards' || needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-6': "needs.route.outputs.windows_mode == 'eight-shards' || needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-7': "needs.route.outputs.windows_mode == 'eight-shards' || needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-8': "needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-9': "needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-10': "needs.route.outputs.windows_mode == 'twelve-shards'",
        'windows-shard-11': "needs.route.outputs.windows_mode == 'twelve-shards'",
    }
    assert len(downloads) == len(expected_downloads)
    assert resolver_i < min(i for i, _ in downloads)
    assert {s['with']['name'].split('-python', 1)[0] for _, s in downloads} == {
        'test-inventory-' + name for name in expected_downloads}
    download_indices = {i for i, _ in all_downloads}
    for i, step in enumerate(steps):
        if i not in download_indices and step.get('id') != 'coverage-proof':
            if _runs(step, '-m', 'scripts.ci_artifact', 'update-json'):
                _success_only(step, "github.event_name == 'push' && github.ref == 'refs/heads/main'")
            else:
                _success_only(step)
    for _, step in downloads:
        label = step['with']['name'].split('-python', 1)[0].removeprefix('test-inventory-')
        _success_only(step, expected_downloads[label])
        assert set(step['with']) == {'name', 'path'}
        output = ('portable' if label == 'portable' else
                  label.removeprefix('windows-')).replace('-', '_') + '_attempt'
        assert step['with']['name'] == (
            'test-inventory-' + label + '-python${{ matrix.python }}-${{ github.sha }}-attempt'
            + '${{ steps.producer-attempts.outputs.' + output + ' }}')
        assert step['with']['path'] == '${{ runner.temp }}/inventory-' + label
    assert _expression(package['env']['WINDOWS_MODE']) == 'needs.route.outputs.windows_mode'
    inventory_i, inventory = _one(steps, lambda s: s.get('id') == 'inventory')
    _inventory_command(inventory)
    identity_i, _ = _one(steps, lambda s: _runs(s, '-m', 'scripts.ci_artifact', 'build-info'))
    source_i, _ = _one(steps, lambda s: _runs(s, 'spt_qt.py', '--self-test'))
    build_i, build = _one(steps, _desktop_build)
    assert _single_command(build) == [
        'build_desktop.py', '--python-profile', '$env:PYTHON_PROFILE', '--output', 'dist',
        '--source-report', '$env:RUNNER_TEMP/source-selftest.json']
    sbom_i, _ = _one(steps, lambda s: _runs(s, '-m', 'scripts.ci_sbom', 'create'))
    update_i, update_step = _one(steps, lambda s: _runs(s, '-m', 'scripts.ci_artifact', 'update-json'))
    assert _expression(update_step['if']) == "github.event_name=='push'&&github.ref=='refs/heads/main'"
    checksum_i, _ = _one(steps, lambda s: _runs(s, '-m', 'scripts.ci_artifact', 'write-checksums'))
    upload_i, upload = _one(steps, lambda s: _action(s, 'actions/upload-artifact') and s.get('id') == 'upload')
    assert upload.get('id') == 'upload'
    assert upload['with']['name'] == 'SPTDownloader-Windows-x64-${{ github.sha }}-python${{ matrix.python }}-attempt${{ github.run_attempt }}'
    assert upload['with']['if-no-files-found'] == 'error'
    assert set(upload['with']['path'].split()) == {
        'dist/SPTDownloader.exe', 'dist/LICENSE.txt', 'dist/README.txt',
        'dist/build-selftest.json', 'dist/build-info.json', 'dist/distribution-sbom.json',
        'dist/update.json', 'dist/SHA256SUMS.txt'}
    readback_i, readback = _one(steps, lambda s: _action(s, 'actions/download-artifact')
                              and 'artifact-ids' in s.get('with', {}))
    assert _expression(readback['with']['artifact-ids']) == 'steps.upload.outputs.artifact-id'
    assert 'name' not in readback['with']
    verify_i, _ = _one(steps, lambda s: _runs(s, '-m', 'scripts.ci_artifact', 'verify'))
    replay_i, replay = _one(steps, lambda s: _desktop_build(s, replay=True))
    assert _single_command(replay) == [
        'build_desktop.py', '--python-profile', '$env:PYTHON_PROFILE',
        '--output', '$env:RUNNER_TEMP/artifact-readback', '--replay-report',
        '$env:RUNNER_TEMP/qt-selftest-readback.json']
    smoke_i, smoke = _one(steps, lambda s: _runs(s, '-m', 'scripts.ci_runtime'))
    assert _expression(smoke['env']['ARTIFACT_ID']) == 'steps.upload.outputs.artifact-id'
    assert _single_command(smoke) == [
        '-m', 'scripts.ci_runtime', '--profile', '$env:PYTHON_PROFILE',
        '--executable', '$env:RUNNER_TEMP/artifact-readback/SPTDownloader.exe',
        '--artifact-id', '$env:ARTIFACT_ID', '--report', '$env:RUNNER_TEMP/packaged-bootstrap.json']
    smoke_upload_i, smoke_upload = _one(steps, lambda s: _action(s, 'actions/upload-artifact')
                                        and s.get('with', {}).get('path') == '${{ runner.temp }}/packaged-bootstrap.json')
    assert smoke_upload['with']['path'] == '${{ runner.temp }}/packaged-bootstrap.json'
    assert smoke_upload['with']['name'] == 'packaged-bootstrap-python${{ matrix.python }}-${{ github.sha }}-attempt${{ github.run_attempt }}'
    assert smoke_upload['with']['if-no-files-found'] == 'error'
    qt_evidence_i, qt_evidence = _one(steps, lambda s: _action(s, 'actions/upload-artifact')
                                      and s['with']['name'].startswith('qt-workspace-'))
    assert qt_evidence['with']['if-no-files-found'] == 'error'
    assert set(qt_evidence['with']['path'].splitlines()) == {
        '${{ runner.temp }}/source-selftest.json', '${{ runner.temp }}/qt-selftest-readback.json'}
    for index in (identity_i, source_i, build_i, sbom_i, update_i, checksum_i, verify_i):
        _single_command(steps[index])
    assert (max(i for i, _ in downloads) < inventory_i < identity_i < source_i
            < build_i < sbom_i < update_i < checksum_i < upload_i < readback_i
            < verify_i < replay_i < smoke_i < smoke_upload_i < qt_evidence_i)
    _, attest_download = _one(jobs['attest']['steps'], lambda s: _action(s, 'actions/download-artifact'))
    assert attest_download['with'] == {
        'artifact-ids': '${{ needs.package.outputs.artifact_id }}',
        'path': 'verified-artifact', 'merge-multiple': True}
    _, attest = _one(jobs['attest']['steps'], lambda s: _action(s, 'actions/attest') and 'subject-path' in s.get('with', {}))
    assert set(attest['with']['subject-path'].split()) == {
        'verified-artifact/SPTDownloader.exe', 'verified-artifact/SHA256SUMS.txt',
        'verified-artifact/build-info.json', 'verified-artifact/distribution-sbom.json'}
    _, archive_attest = _one(jobs['attest']['steps'], lambda s: _action(s, 'actions/attest') and 'subject-digest' in s.get('with', {}))
    assert archive_attest['with']['subject-name'] == 'SPTDownloader-Windows-x64.zip'
    assert archive_attest['with']['subject-digest'] == 'sha256:${{ needs.package.outputs.artifact_digest }}'
    assert package['outputs']['artifact_digest'] == '${{ steps.upload.outputs.artifact-digest }}'
    assert package['outputs']['artifact_id'] == '${{ steps.upload.outputs.artifact-id }}'

    windows = jobs['windows']
    assert windows['runs-on'] == 'windows-2022' and _needs(windows) == {'route'}
    assert windows['timeout-minutes'] == 30 and package['timeout-minutes'] == 20
    assert windows['strategy']['fail-fast'] is False and windows['strategy']['max-parallel'] == 12
    assert _expression(windows['strategy']['matrix']) == 'fromJSON(needs.route.outputs.windows_matrix)'
    test_i, test = _one(windows['steps'], lambda s: s.get('id') == 'tests')
    _success_only(test)
    args = _windows_arguments(test)
    _complete_pytest_arguments(args, 'windows')
    assert args[:3] == ['-m', 'pytest', 'tests']
    assert args[args.index('--ci-workload') + 1] == 'windows'
    assert {'--ci-manifest', '--basetemp'} <= set(args)
    assert 'RUNNER_TEMP' in args[args.index('--basetemp') + 1]
    assert not any(a in {'-n', '--numprocesses', '--ci-shard', '--ci-benchmark', '&', ';'}
                   or a.startswith(('--ci-shard=', '--numprocesses=')) for a in args)
    fresh_i, fresh = _one(windows['steps'], lambda s: _runs(s, '-m', 'scripts.ci_runtime'))
    _success_only(fresh, "matrix.mode == 'serial' || matrix.mode == 'shard-0'")
    _single_command(fresh)
    assert fresh_i > test_i
    portable_steps = jobs['portable']['steps']
    portable_i, portable_tests = _one(portable_steps, lambda s: s.get('id') == 'tests')
    _success_only(portable_tests)
    _complete_pytest_arguments(_portable_arguments(portable_tests), 'portable')
    lock_i, _ = _one(portable_steps, lambda s: _runs(s, '-m', 'scripts.update_locks', '--check'))
    lint_i, lint = _one(portable_steps, lambda s: s.get('id') == 'lint')
    _success_only(lint)
    assert _single_command(lint) == ['-m', 'ruff', 'check', '--output-format', 'github', '.']
    focus_i, focus = _one(portable_steps, lambda s: s.get('id') == 'lint-coretax')
    _success_only(focus)
    assert _single_command(focus) == [
        '-m', 'ruff', 'check', '--output-format', 'github', '--select', 'F811,F841',
        'coretax_browser.py', 'coretax_json_capture.py',
    ]
    assert lock_i < lint_i < focus_i < portable_i
    for step in windows['steps']:
        if _action(step, 'actions/upload-artifact'):
            if step.get('id') == 'coverage-upload':
                continue  # Independently checked with raw data and all three source slots.
            prefix = 'test-inventory' if step['with']['path'].endswith('/test-inventory.json') else 'test-results'
            assert step['with']['name'] == prefix + '-windows-${{ matrix.mode }}-python${{ matrix.python }}-${{ github.sha }}-attempt${{ github.run_attempt }}'
    validate_windows_coverage(document)


def validate_measurements(document, job_names):
    expected_guard = "always()&&steps.tests.outcome!='skipped'"
    for name in job_names:
        steps = document['jobs'][name]['steps']
        start_i, _ = _one(steps, lambda s: _runs(s, '-m', 'scripts.ci_report', 'start'))
        uv_i, _ = _one(steps, lambda s: _action(s, 'astral-sh/setup-uv'))
        tests_i, tests = _one(steps, lambda s: s.get('id') == 'tests')
        _success_only(tests)
        args = (_windows_arguments(tests) if name == 'windows' else _portable_arguments(tests))
        _complete_pytest_arguments(args, 'portable' if name == 'portable' else 'windows')
        assert args[:3] == ['-m', 'pytest', 'tests']
        assert all(option in args for option in ('--junitxml', 'junit_logging=no', 'junit_log_passing_tests=false'))
        report_i, report = _one(steps, lambda s: _runs(s, '-m', 'scripts.ci_report', 'report'))
        assert _expression(report.get('if')) == expected_guard
        _single_command(report)
        result_files = {'test-results.xml', 'test-measurements.json'}
        coverage_indices = []
        if name == 'portable':
            for format_name in ('xml', 'json'):
                coverage_i, coverage = _one(steps, lambda s: _runs(s, '-m', 'coverage', format_name))
                _success_only(coverage, expected_guard)
                filename = f'coverage-portable.{format_name}'
                assert _single_command(coverage) == [
                    '-m', 'coverage', format_name, '--rcfile=.coveragerc',
                    '-o', '$RUNNER_TEMP/' + filename]
                assert report_i < coverage_i
                coverage_indices.append(coverage_i)
                result_files.add(filename)
        uploads = [(i, s) for i, s in enumerate(steps) if _action(s, 'actions/upload-artifact')]
        assert len(uploads) == (3 if name in {'portable', 'windows'} else 2)
        paths = []
        for i, step in uploads:
            assert step.get('continue-on-error', False) is False
            assert step['with']['if-no-files-found'] == 'error'
            lines = [line.strip() for line in step['with']['path'].splitlines() if line.strip()]
            filenames = {line.rsplit('/', 1)[-1] for line in lines}
            if name == 'portable' and step['with']['name'].startswith('quality-'):
                assert _expression(step.get('if')) == "always()&&steps.quality.outcome!='skipped'"
                assert set(lines) == {'${{ runner.temp }}/' + filename for filename in
                                      ('mypy.xml', 'bandit.json', 'quality-negative.json')}
                assert len(lines) == 3
                continue
            assert _expression(step.get('if')) == expected_guard
            if name == 'windows' and step.get('id') == 'coverage-upload':
                assert set(lines) == {'${{ runner.temp }}/' + filename for filename in
                                      ('.coverage.${{ matrix.mode }}', 'test-inventory.json')}
                assert len(lines) == 2
                assert step['with']['include-hidden-files'] is True
                continue
            if name == 'portable':
                assert len(lines) == len(filenames)
                assert set(lines) == {'${{ runner.temp }}/' + filename for filename in filenames}
                if filenames == result_files:
                    assert all(coverage_i < i for coverage_i in coverage_indices)
            paths.append(filenames)
            assert report_i < i
        assert {'test-inventory.json'} in paths and result_files in paths
        assert start_i < uv_i < tests_i < report_i


def validate_windows_coverage(document):
    """Raw data, inventory identity, selection and gating form one pipeline."""
    windows = document['jobs']['windows']['steps']
    package = document['jobs']['package']['steps']
    tests_i, tests = _one(windows, lambda s: s.get('id') == 'tests')
    _success_only(tests)
    _complete_pytest_arguments(_windows_arguments(tests), 'windows')
    upload_i, upload = _one(windows, lambda s: s.get('id') == 'coverage-upload')
    assert _action(upload, 'actions/upload-artifact')
    assert _expression(upload.get('if')) == "always()&&steps.tests.outcome!='skipped'"
    assert not upload.get('continue-on-error', False)
    assert upload['with']['include-hidden-files'] is True
    assert upload['with']['if-no-files-found'] == 'error'
    assert upload['with']['name'] == 'windows-coverage-${{ matrix.mode }}-python${{ matrix.python }}-${{ github.sha }}-attempt${{ github.run_attempt }}'
    lines = upload['with']['path'].splitlines()
    assert len(lines) == 2 and set(lines) == {'${{ runner.temp }}/' + name for name in
        ('.coverage.${{ matrix.mode }}', 'test-inventory.json')}
    gate_i, gate = _one(package, lambda s: s.get('id') == 'coverage-gate')
    _success_only(gate)
    assert _single_command(gate) == [
        '-m', 'scripts.coverage_ratchet', '--root', '$env:RUNNER_TEMP/coverage-input',
        '--mode', '$env:WINDOWS_MODE', '--python-version', '$env:PYTHON_VERSION',
        '--commit', '$env:GITHUB_SHA', '--run-id', '$env:GITHUB_RUN_ID',
        '--run-attempt', '$env:GITHUB_RUN_ATTEMPT',
        '--producer-manifest', '$env:RUNNER_TEMP/producer-attempts.json',
        '--base', '$env:COVERAGE_BASE',
        '--output', '$env:RUNNER_TEMP/coverage-proof']
    assert _expression(gate['env']['COVERAGE_BASE']) == "github.event.pull_request.base.sha||github.event.before||''"
    inventory_i, _ = _one(package, lambda s: s.get('id') == 'inventory')
    build_i, _ = _one(package, _desktop_build)
    assert inventory_i < gate_i < build_i
    for slot in ('serial', *(f'shard-{i}' for i in range(12))):
        download_i, download = _one(package, lambda s: s.get('id') == 'coverage-' + slot)
        if slot == 'serial':
            condition = "needs.route.outputs.windows_mode == 'serial'"
        else:
            index = int(slot.split('-')[1])
            condition = ' || '.join(
                f"needs.route.outputs.windows_mode == '{mode}'"
                for mode, count in (('two-shards', 2), ('four-shards', 4),
                                    ('six-shards', 6), ('eight-shards', 8),
                                    ('twelve-shards', 12))
                if index < count
            )
        _success_only(download, condition)
        assert _action(download, 'actions/download-artifact')
        assert download['with'] == {
            'name': 'windows-coverage-' + slot + '-python${{ matrix.python }}-${{ github.sha }}-attempt'
                    + '${{ steps.producer-attempts.outputs.' + slot.replace('-', '_') + '_attempt }}',
            'path': '${{ runner.temp }}/coverage-input/' + slot}
        assert inventory_i < download_i < gate_i
    checkout_i, checkout = _one(package, lambda s: _action(s, 'actions/checkout'))
    assert checkout['with']['fetch-depth'] == 0 and checkout_i < inventory_i
    proof_i, proof = _one(package, lambda s: s.get('id') == 'coverage-proof')
    assert gate_i < proof_i < build_i
    assert _action(proof, 'actions/upload-artifact') and not proof.get('continue-on-error', False)
    assert _expression(proof.get('if')) == "always()&&steps.coverage-gate.outcome!='skipped'"
    assert proof['with']['if-no-files-found'] == 'error'
    assert proof['with']['name'] == 'coverage-windows-python${{ matrix.python }}-${{ github.sha }}-attempt${{ github.run_attempt }}'
    assert set(proof['with']['path'].splitlines()) == {'${{ runner.temp }}/coverage-proof/' + name for name in
        ('coverage-windows.json', 'coverage-windows.xml', 'coverage-gate.json')}
