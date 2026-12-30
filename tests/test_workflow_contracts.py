"""Workflow structure is executable policy, not a search for text in comments."""
from copy import deepcopy
import importlib
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def contract():
    assert importlib.util.find_spec('support_workflows') is not None, 'Structured workflow contracts are missing'
    return importlib.import_module('support_workflows')


def production():
    return contract().load_workflow(ROOT / '.github/workflows/windows-build.yml')


def test_packaging_waits_for_exact_uploaded_artifact_before_strict_readback():
    workflow = production()
    package = workflow['jobs']['package']
    steps = package['steps']
    upload = next(step for step in steps if step.get('id') == 'upload')
    wait = next(step for step in steps if step.get('name', '').startswith(
        'Wait for the uploaded artifact to appear'))
    readback = next(step for step in steps if 'artifact-ids' in step.get('with', {}))
    assert steps.index(upload) < steps.index(wait) < steps.index(readback)
    assert package['permissions'] == {'contents': 'read', 'actions': 'read'}
    assert wait['env']['ARTIFACT_ID'] == '${{ steps.upload.outputs.artifact-id }}'
    assert '${{ github.sha }}' in wait['env']['ARTIFACT_NAME']
    assert '${{ github.run_attempt }}' in wait['env']['ARTIFACT_NAME']
    # PR artifacts embed the synthetic merge SHA in the name, but the API
    # reports the actual pull-request head as workflow_run.head_sha.
    assert wait['env']['SOURCE_HEAD_SHA'] == '${{ github.event.pull_request.head.sha || github.sha }}'
    assert '$env:SOURCE_HEAD_SHA' in wait['run']
    # gh api defaults to pretty multi-line JSON; parsing each pipeline item
    # separately can throw before the exact-artifact readiness gate is reached.
    assert 'ConvertFrom-Json -InputObject ($json -join "`n")' in wait['run']
    assert '$json | ConvertFrom-Json' not in wait['run']
    assert readback['with']['artifact-ids'] == wait['env']['ARTIFACT_ID']
    assert wait.get('continue-on-error') is not True
    script = wait['run']
    for required in ('-le 15', 'Start-Sleep -Seconds 3',
                     'Duplicate exact artifact ID', 'workflow_run.head_sha',
                     'visible = 0', 'visible++', 'throw'):
        assert required in script
    assert readback.get('continue-on-error') is not True


def test_current_production_workflow_preserves_real_gate_and_artifact_order():
    contract().validate_production(production())


@pytest.mark.parametrize('mutation', ['missing', 'duplicate', 'before-readback'])
def test_qt_replay_must_run_once_after_artifact_verification(mutation):
    workflow = production()
    steps = workflow['jobs']['package']['steps']
    replay = next(step for step in steps if '--replay-report' in step.get('run', ''))
    if mutation == 'missing':
        steps.remove(replay)
    elif mutation == 'duplicate':
        steps.insert(steps.index(replay), deepcopy(replay))
    else:
        readback = next(step for step in steps if 'artifact-ids' in step.get('with', {}))
        steps.remove(replay)
        steps.insert(steps.index(readback), replay)
    with pytest.raises(AssertionError):
        contract().validate_production(workflow)


@pytest.mark.parametrize('permissions', [
    {'contents': 'write', 'actions': 'read'},
    {'contents': 'read', 'actions': 'write'},
    {'contents': 'read', 'actions': 'read', 'id-token': 'write'},
    {'contents': 'read'},
])
def test_packaging_artifact_index_cannot_widen_or_omit_scoped_permissions(
        permissions):
    workflow = deepcopy(production())
    workflow['jobs']['package']['permissions'] = permissions
    with pytest.raises(AssertionError, match='package'):
        contract().validate_production(workflow)


def test_windows_coverage_is_combined_and_gated_before_packaging():
    assert hasattr(contract(), 'validate_windows_coverage'), 'Windows coverage pipeline is missing'
    contract().validate_windows_coverage(production())


@pytest.mark.parametrize('mutation', [
    'missing-wrapper', 'different-config', 'missing-raw', 'missing-inventory',
    'missing-shard-download', 'wrong-run-artifact', 'portable-data',
    'missing-gate', 'ignored-gate', 'masked-gate', 'gate-after-build',
])
def test_windows_coverage_cannot_be_replaced_by_partial_or_ungated_data(mutation):
    assert hasattr(contract(), 'validate_windows_coverage'), 'Windows coverage pipeline is missing'
    document = deepcopy(production())
    windows = document['jobs']['windows']['steps']
    package = document['jobs']['package']['steps']
    tests = next(s for s in windows if s.get('id') == 'tests')
    raw = next(s for s in windows if s.get('id') == 'coverage-upload')
    download = next(s for s in package if s.get('id') == 'coverage-shard-1')
    gate_step = next(s for s in package if s.get('id') == 'coverage-gate')
    if mutation == 'missing-wrapper':
        tests['run'] = tests['run'].replace("'-m', 'coverage', 'run', '--rcfile=.coveragerc', ", '')
    elif mutation == 'different-config':
        tests['run'] = tests['run'].replace('--rcfile=.coveragerc', '--rcfile=/dev/null')
    elif mutation in {'missing-raw', 'missing-inventory'}:
        match = '.coverage.' if mutation == 'missing-raw' else 'test-inventory.json'
        raw['with']['path'] = '\n'.join(line for line in raw['with']['path'].splitlines() if match not in line)
    elif mutation == 'missing-shard-download':
        package.remove(download)
    elif mutation == 'wrong-run-artifact':
        download['with']['name'] = 'windows-coverage-latest'
    elif mutation == 'portable-data':
        download['with']['path'] = '${{ runner.temp }}/coverage-input/portable'
    elif mutation == 'missing-gate':
        package.remove(gate_step)
    elif mutation == 'ignored-gate':
        gate_step['continue-on-error'] = True
    elif mutation == 'masked-gate':
        gate_step['run'] += '\nexit 0'
    else:
        package.remove(gate_step)
        package.append(gate_step)
    with pytest.raises(AssertionError):
        contract().validate_windows_coverage(document)


def test_diagnostics_survive_attempted_test_failure_in_every_test_job():
    contract().validate_measurements(production(), ('portable', 'windows'))

@pytest.mark.parametrize('workload, reviewed, unreviewed', [
    ('portable', '--durations=10', '--durations=30'),
    ('windows', '--durations=30', '--durations=10'),
])
def test_pytest_profiling_depth_is_reviewed_per_workload(workload, reviewed, unreviewed):
    document = deepcopy(production())
    tests = next(step for step in document['jobs'][workload]['steps']
                 if step.get('id') == 'tests')
    assert reviewed in tests['run']
    tests['run'] = tests['run'].replace(reviewed, unreviewed)
    with pytest.raises(AssertionError, match='Pytest selection|evidence options'):
        contract().validate_measurements(document, ('portable', 'windows'))


@pytest.mark.parametrize('mutation', [
    'missing-test-dependency', 'wrong-job-dependency', 'upload-before-build',
    'comment-only-build', 'missing-readback', 'wrong-artifact-id', 'unverified-upload',
    'extra-payload-file', 'skipped-aggregate', 'wrong-needs-input',
    'privileged-tests', 'ignored-test-failure', 'unbound-shard-arguments',
    'untrusted-attestation', 'disabled-fresh-worker', 'unreachable-gate',
    'masked-gate-exit', 'changed-literal-mode',
])
def test_production_contract_rejects_broken_pipeline(mutation):
    document = deepcopy(production())
    jobs = document['jobs']
    package = jobs['package']['steps']
    upload = next(s for s in package if s.get('id') == 'upload')
    build = next(s for s in package if 'build_desktop.py' in s.get('run', ''))
    readback = next(s for s in package if 'artifact-ids' in s.get('with', {}))
    tests = next(s for s in jobs['windows']['steps'] if s.get('id') == 'tests')
    if mutation == 'missing-test-dependency':
        jobs['package']['needs'].remove('windows')
    elif mutation == 'wrong-job-dependency':
        jobs['portable']['needs'] = jobs['package']['needs']
        jobs['package']['needs'] = ['route']
    elif mutation == 'upload-before-build':
        package.remove(upload)
        package.insert(0, upload)
    elif mutation == 'comment-only-build':
        build['run'] = '# ' + build['run']
    elif mutation == 'missing-readback':
        package.remove(readback)
    elif mutation == 'wrong-artifact-id':
        readback['with']['artifact-ids'] = '123456'
    elif mutation == 'unverified-upload':
        next(s for s in package if 'write-checksums' in s.get('run', ''))['continue-on-error'] = True
    elif mutation == 'extra-payload-file':
        upload['with']['path'] += '\nprivate-profile/**'
    elif mutation == 'skipped-aggregate':
        jobs['validate']['if'] = 'success()'
    elif mutation == 'wrong-needs-input':
        jobs['validate']['steps'][-1]['env']['CI_NEEDS'] = '{}'
    elif mutation == 'privileged-tests':
        jobs['windows']['permissions'] = {'contents': 'write'}
    elif mutation == 'ignored-test-failure':
        tests['continue-on-error'] = True
    elif mutation == 'unbound-shard-arguments':
        tests['run'] += ' --ci-benchmark --ci-shard 0/2'
    elif mutation == 'untrusted-attestation':
        jobs['attest']['if'] = "needs.route.outputs.mode == 'full'"
    elif mutation == 'disabled-fresh-worker':
        next(s for s in jobs['windows']['steps'] if 'scripts.ci_runtime' in s.get('run', ''))['if'] = False
    elif mutation == 'unreachable-gate':
        gate = jobs['validate']['steps'][-1]
        gate['run'] = 'if false; then\n' + gate['run'] + '\nfi'
    elif mutation == 'masked-gate-exit':
        jobs['validate']['steps'][-1]['run'] += '\nexit 0'
    else:
        jobs['package']['if'] = "needs.route.outputs.mode == 'f ull'"
    with pytest.raises(AssertionError):
        contract().validate_production(document)


@pytest.mark.parametrize('mutation', [
    'missing-lint', 'comment-only-lint', 'masked-lint-exit', 'ignored-lint-failure',
    'skipped-lint', 'narrowed-lint', 'lint-after-tests', 'missing-coverage-wrapper',
    'different-coverage-config', 'extra-coverage-selection', 'masked-portable-exit',
    'ignored-portable-failure',
])
def test_portable_quality_cannot_bypass_lint_or_change_test_execution(mutation):
    document = deepcopy(production())
    steps = document['jobs']['portable']['steps']
    lint = next(s for s in steps if s.get('id') == 'lint')
    tests = next(s for s in steps if s.get('id') == 'tests')
    if mutation == 'missing-lint':
        steps.remove(lint)
    elif mutation == 'comment-only-lint':
        lint['run'] = '# ' + lint['run']
    elif mutation == 'masked-lint-exit':
        lint['run'] += ' || true'
    elif mutation == 'ignored-lint-failure':
        lint['continue-on-error'] = True
    elif mutation == 'skipped-lint':
        lint['if'] = 'false'
    elif mutation == 'narrowed-lint':
        lint['run'] = lint['run'].rstrip().removesuffix('.') + 'scripts/'
    elif mutation == 'lint-after-tests':
        steps.remove(lint)
        steps.insert(steps.index(tests) + 1, lint)
    elif mutation == 'missing-coverage-wrapper':
        tests['run'] = tests['run'].replace('-m coverage run --rcfile=.coveragerc ', '')
    elif mutation == 'different-coverage-config':
        tests['run'] = tests['run'].replace('--rcfile=.coveragerc', '--rcfile=/dev/null')
    elif mutation == 'extra-coverage-selection':
        tests['run'] = tests['run'].replace('--rcfile=.coveragerc', '--rcfile=.coveragerc --include=scripts/*')
    elif mutation == 'masked-portable-exit':
        tests['run'] += ' || true'
    else:
        tests['continue-on-error'] = True
    with pytest.raises(AssertionError):
        contract().validate_production(document)


@pytest.mark.parametrize('format_name', ['xml', 'json'])
@pytest.mark.parametrize('mutation', [
    'missing-report', 'missing-failure-guard', 'ignored-report-failure',
    'masked-report-exit', 'wrong-output-directory', 'upload-before-report',
])
def test_portable_coverage_reports_must_survive_failure_and_precede_upload(format_name, mutation):
    document = deepcopy(production())
    steps = document['jobs']['portable']['steps']
    report = next(s for s in steps if s.get('id') == 'coverage-' + format_name)
    upload = next(s for s in steps if 'test-results-portable-' in s.get('with', {}).get('name', ''))
    if mutation == 'missing-report':
        steps.remove(report)
    elif mutation == 'missing-failure-guard':
        report.pop('if')
    elif mutation == 'ignored-report-failure':
        report['continue-on-error'] = True
    elif mutation == 'masked-report-exit':
        report['run'] += ' || true'
    elif mutation == 'wrong-output-directory':
        report['run'] = report['run'].replace('$RUNNER_TEMP/', './')
    else:
        steps.remove(report)
        steps.insert(steps.index(upload) + 1, report)
    with pytest.raises(AssertionError):
        contract().validate_measurements(document, ('portable',))


@pytest.mark.parametrize('mutation', ['missing-xml', 'missing-json', 'wildcard', 'wrong-directory'])
def test_portable_coverage_artifact_keeps_only_the_declared_report_paths(mutation):
    document = deepcopy(production())
    upload = next(s for s in document['jobs']['portable']['steps']
                  if 'test-results-portable-' in s.get('with', {}).get('name', ''))
    lines = upload['with']['path'].splitlines()
    if mutation in {'missing-xml', 'missing-json'}:
        suffix = mutation.removeprefix('missing-')
        lines = [line for line in lines if not line.endswith('coverage-portable.' + suffix)]
    elif mutation == 'wildcard':
        lines.append('${{ runner.temp }}/**')
    else:
        lines = [line.replace('${{ runner.temp }}/coverage-', 'private-output/coverage-') for line in lines]
    upload['with']['path'] = '\n'.join(lines)
    with pytest.raises(AssertionError):
        contract().validate_measurements(document, ('portable',))


@pytest.mark.parametrize('mutation', [
    'serial-default', 'repository-variable-mode', 'shared-dispatch-concurrency',
    'disabled-pr-supersession', 'unbound-windows-matrix', 'missing-shard-download',
    'colliding-shard-directories', 'wrong-shard-download-condition',
    'single-shard-verification', 'unbound-inventory-run', 'unbound-inventory-attempt',
    'masked-inventory-exit', 'unbound-shard-selection', 'missing-shard-selection',
    'masked-pytest-exit', 'duplicated-worker-bootstrap', 'missing-shard-worker-bootstrap',
    'cold-build-restores-cache', 'both-shards-save-cache', 'colliding-shard-artifacts',
    'missing-attempt-suffix', 'overwrite-old-attempt', 'wrong-attestation-artifact',
    'fail-fast-shards',
])
def test_dispatch_pilot_contract_rejects_incomplete_or_unbound_pipeline(mutation):
    document = deepcopy(production())
    jobs = document['jobs']
    windows, package = jobs['windows'], jobs['package']
    tests = next(s for s in windows['steps'] if s.get('id') == 'tests')
    inventory = next(s for s in package['steps'] if s.get('id') == 'inventory')
    shard_one = next(s for s in package['steps'] if
                     'test-inventory-windows-shard-1-' in s.get('with', {}).get('name', ''))
    fresh = next(s for s in windows['steps'] if 'scripts.ci_runtime' in s.get('run', ''))
    windows_uv = next(s for s in windows['steps'] if s.get('uses', '').startswith('astral-sh/setup-uv@'))
    upload = next(s for s in windows['steps'] if s.get('uses', '').startswith('actions/upload-artifact@'))
    if mutation == 'serial-default':
        document['on']['workflow_dispatch']['inputs']['windows_mode']['default'] = 'serial'
    elif mutation == 'repository-variable-mode':
        step = next(s for s in jobs['route']['steps'] if s.get('id') == 'route')
        step['env']['WINDOWS_MODE_INPUT'] = '${{ vars.WINDOWS_MODE }}'
    elif mutation == 'shared-dispatch-concurrency':
        document['concurrency']['group'] = 'windows-build-${{ github.event_name }}-${{ github.event.pull_request.number || github.ref }}'
    elif mutation == 'disabled-pr-supersession':
        document['concurrency']['cancel-in-progress'] = False
    elif mutation == 'unbound-windows-matrix':
        windows['strategy']['matrix'] = '${{ fromJSON(needs.route.outputs.python_matrix) }}'
    elif mutation == 'missing-shard-download':
        package['steps'].remove(shard_one)
    elif mutation == 'colliding-shard-directories':
        shard_one['with']['path'] = '${{ runner.temp }}/inventory-windows-shard-0'
    elif mutation == 'wrong-shard-download-condition':
        shard_one['if'] = "needs.route.outputs.windows_mode == 'serial'"
    elif mutation == 'single-shard-verification':
        inventory['run'] = inventory['run'].replace(
            '"$env:RUNNER_TEMP/inventory-windows-shard-1/test-inventory.json"', '')
    elif mutation == 'unbound-inventory-run':
        inventory['run'] = inventory['run'].replace('$env:GITHUB_RUN_ID', '123')
    elif mutation == 'unbound-inventory-attempt':
        inventory['run'] = inventory['run'].replace('$env:GITHUB_RUN_ATTEMPT', '1')
    elif mutation == 'masked-inventory-exit':
        inventory['run'] = inventory['run'].replace('exit $LASTEXITCODE', 'exit 0')
    elif mutation == 'unbound-shard-selection':
        tests['env']['CI_SHARD'] = '0/2'
    elif mutation == 'missing-shard-selection':
        tests['run'] = tests['run'].replace("$pytestArgs += @('--ci-shard', \"$env:CI_SHARD\")",
                                             "# $pytestArgs += @('--ci-shard', \"$env:CI_SHARD\")")
    elif mutation == 'masked-pytest-exit':
        tests['run'] = tests['run'].replace('exit $LASTEXITCODE', 'exit 0')
    elif mutation == 'duplicated-worker-bootstrap':
        fresh.pop('if')
    elif mutation == 'missing-shard-worker-bootstrap':
        fresh['if'] = "matrix.mode == 'serial'"
    elif mutation == 'cold-build-restores-cache':
        step = next(s for s in package['steps'] if s.get('uses', '').startswith('astral-sh/setup-uv@'))
        step['with']['restore-cache'] = True
    elif mutation == 'both-shards-save-cache':
        windows_uv['with']['save-cache'] = "${{ github.event_name == 'push' && github.ref == 'refs/heads/main' }}"
    elif mutation == 'colliding-shard-artifacts':
        upload['with']['name'] = upload['with']['name'].replace('-${{ matrix.mode }}', '')
    elif mutation == 'missing-attempt-suffix':
        upload['with']['name'] = upload['with']['name'].replace('-attempt${{ github.run_attempt }}', '')
    elif mutation == 'overwrite-old-attempt':
        upload['with']['overwrite'] = True
    elif mutation == 'wrong-attestation-artifact':
        step = next(s for s in jobs['attest']['steps'] if s.get('uses', '').startswith('actions/download-artifact@'))
        step['with']['artifact-ids'] = '${{ needs.package.outputs.unrelated }}'
    else:
        windows['strategy']['fail-fast'] = True
    with pytest.raises(AssertionError):
        contract().validate_production(document)


@pytest.mark.parametrize('job', ['portable', 'windows'])
def test_each_diagnostic_upload_needs_its_own_failure_guard(job):
    document = deepcopy(production())
    uploads = [s for s in document['jobs'][job]['steps'] if s.get('uses', '').startswith('actions/upload-artifact@')]
    assert len(uploads) == (3 if job in {'portable', 'windows'} else 2)
    for index in range(len(uploads)):
        broken = deepcopy(document)
        selected = [s for s in broken['jobs'][job]['steps'] if s.get('uses', '').startswith('actions/upload-artifact@')]
        selected[index].pop('if')
        with pytest.raises(AssertionError):
            contract().validate_measurements(broken, (job,))


@pytest.mark.parametrize('job', ['portable', 'windows'])
@pytest.mark.parametrize('option', ['--collect-only', '--ignore=tests/test_unified_login_flow.py'])
def test_matching_manifests_cannot_hide_unexecuted_or_common_filtered_tests(job, option):
    document = deepcopy(production())
    step = next(s for s in document['jobs'][job]['steps'] if s.get('id') == 'tests')
    if job == 'portable':
        step['run'] += ' ' + option
    else:
        step['run'] = step['run'].replace("'-q'", "'-q', '" + option + "'", 1)
    with pytest.raises(AssertionError):
        contract().validate_measurements(document, (job,))
    with pytest.raises(AssertionError):
        contract().validate_production(document)


def test_equivalent_yaml_layout_does_not_break_workflow_contract(tmp_path):
    import yaml
    value = production()
    value['jobs']['package']['needs'].reverse()
    value['jobs']['validate']['needs'].reverse()
    value['jobs']['validate']['if'] = '${{ always() }}'
    value['on'] = {key: value['on'][key] for key in reversed(value['on'])}
    path = tmp_path / 'equivalent.yml'
    path.write_text('# Ignored explanatory text: --ci-shard upload-artifact\n' +
                    yaml.safe_dump(value, sort_keys=False, default_flow_style=False), encoding='utf-8')
    contract().validate_production(contract().load_workflow(path))


def test_workflow_loader_keeps_on_as_a_key_and_real_boolean_values(tmp_path):
    path = tmp_path / 'workflow.yml'
    path.write_text('on:\n  workflow_dispatch:\npermissions:\n  contents: read\njobs: {}\nvalue: false\n', encoding='utf-8')
    document = contract().load_workflow(path)
    assert 'on' in document and True not in document
    assert document['value'] is False


def test_workflow_loader_rejects_duplicate_keys(tmp_path):
    path = tmp_path / 'duplicate.yml'
    path.write_text('jobs:\n  package: {}\n  package: {needs: []}\n', encoding='utf-8')
    with pytest.raises(ValueError, match='Duplicate'):
        contract().load_workflow(path)


@pytest.mark.parametrize('job', ['portable', 'windows'])
def test_echoed_diagnostic_arguments_do_not_replace_pytest_arguments(job):
    document = deepcopy(production())
    step = next(s for s in document['jobs'][job]['steps'] if s.get('id') == 'tests')
    step['run'] = 'echo "--junitxml junit_logging=no junit_log_passing_tests=false"'
    with pytest.raises(AssertionError):
        contract().validate_measurements(document, (job,))


def test_duplicate_workflow_keys_cannot_hide_behind_merge_overrides(tmp_path):
    path = tmp_path / 'merge.yml'
    path.write_text('base: &base {needs: [route]}\njobs:\n  package:\n    <<: *base\n    needs: []\n', encoding='utf-8')
    with pytest.raises(ValueError, match='Duplicate'):
        contract().load_workflow(path)
