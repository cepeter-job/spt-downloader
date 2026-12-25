"""Hosted synthetic profile for capture observation metadata access (#567).

Compares legacy JSON encode/decode copies over plain builtin DTO storage with
detached direct copying over frozen ingress metadata for the public
request_observations path, and legacy full-copy polling with the private
six-field snapshot view for matched internal filtered reads. Each sample runs
in its own process so timings stay isolated. No live browser, portal data, or
private capture is involved.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time

CALLS = 100
REPETITIONS = 5
CHILD_TIMEOUT = 60
MODES = ('legacy-json', 'optimized',
         'legacy-internal-json', 'optimized-internal-view')
CASES = {'small-64': 64, 'medium-256': 256, 'large-1024': 1024}
ORIGIN = 'https://coretax.intranet.pajak.go.id'
TAXPAYER = '0000000000000001'
RECORD = 'synthetic-record'
ENDPOINT = ORIGIN + '/returnsheet/api/loadndvat/lc-grid'
BOUND_URL = ORIGIN + '/returnsheets/id-ID/fixture-return/' + TAXPAYER + '/' + RECORD


def _require(condition, description):
    if not condition:
        raise RuntimeError(description)


class _Frame:
    url = BOUND_URL


class _Page:
    def __init__(self, context):
        self.context = context
        self.url = BOUND_URL
        self.main_frame = _Frame()

    def is_closed(self):
        return False

    def opener(self):
        return None


def _request_payload(index):
    return {
        'ReturnSheetRecordId': '0' * 32,
        'First': (index % 16) * 10,
        'Rows': 10,
        'Filters': [],
        'SortField': '',
        'SortOrder': 1,
        'LanguageId': 'id-ID',
        'Nested': {'Codes': [f'c{index % 7}', None, True, index + 0.5]},
    }


def _capture(count, *, frozen):
    from coretax_json_capture import DetailJsonCapture, _freeze_observation_value

    context = object()
    page = _Page(context)
    other = _Page(object())
    capture = object.__new__(DetailJsonCapture)
    capture.context = context
    capture.page = page
    capture._active = True
    capture._bound = page
    capture._bound_url = BOUND_URL
    capture.taxpayer_id = TAXPAYER
    capture.record_id = RECORD
    capture.check_cancel = None
    capture._observations = []
    for index in range(count):
        payload = _request_payload(index)
        if frozen:
            payload = _freeze_observation_value(payload)
        capture._observations.append({
            'target': other if index % 11 == 10 else page,
            'url': ENDPOINT,
            'method': 'POST',
            'frame_url': BOUND_URL if index % 2 else ORIGIN + '/returnsheets/id-ID/fixture-return',
            'sequence': index + 1,
            'request_json': payload,
            'status': 200 if index % 3 else None,
        })
    return capture


def _legacy_request_observations(capture):
    capture._cancel()
    capture._verify_binding()
    keys = ('url', 'method', 'frame_url', 'sequence', 'request_json', 'status')
    return json.loads(json.dumps([{key: item.get(key) for key in keys}
                                  for item in capture._observations
                                  if item['target'] is capture._bound]))


def _internal_filter(observations):
    return [item for item in observations
            if item['url'] == ENDPOINT and item['method'] == 'POST'
            and item['sequence'] > 0 and item['status'] in (None, 200)]


def _validate_optimized(capture, expected_public, expected_internal):
    from coretax_json_capture import _FrozenDict, _FrozenList

    _require(all(isinstance(item['request_json'], (_FrozenDict, _FrozenList))
                 for item in capture._observations
                 if item['target'] is capture._bound), 'frozen-fixture')
    optimized_public = capture.request_observations()
    _require(optimized_public == expected_public, 'metadata-parity')
    snapshots = capture._bound_observations()
    _require(_internal_filter(snapshots) == expected_internal,
             'internal-metadata-parity')
    _require(all(tuple(item) == ('url', 'method', 'frame_url', 'sequence',
                                 'request_json', 'status')
                 for item in snapshots), 'snapshot-shape')
    optimized_public[0]['url'] = 'mutated'
    optimized_public[0]['status'] = 401
    optimized_public[0]['request_json']['Filters'].append('mutated')
    optimized_public[0]['request_json']['Nested']['Codes'].append('mutated')
    _require(capture.request_observations() == expected_public, 'detached-copy')
    snapshot = capture._bound_observations()
    snapshot[0]['url'] = 'mutated'
    snapshot[0]['status'] = 401
    try:
        snapshot[0]['request_json']['Filters'].append('mutated')
    except TypeError:
        pass
    else:
        raise RuntimeError('snapshot-read-only')
    _require(capture.request_observations() == expected_public, 'snapshot-detached')


def _validate_legacy(capture, expected_public, expected_internal):
    _require(all(type(item['request_json']) is dict
                 for item in capture._observations
                 if item['target'] is capture._bound), 'plain-fixture')
    observed_public = _legacy_request_observations(capture)
    _require(observed_public == expected_public, 'metadata-parity')
    _require(_internal_filter(observed_public) == expected_internal,
             'internal-metadata-parity')


def _timed(capture, mode):
    from coretax_json_capture import _scoped_observations

    started = time.perf_counter()
    if mode == 'legacy-json':
        for _ in range(CALLS):
            result = _legacy_request_observations(capture)
    elif mode == 'optimized':
        for _ in range(CALLS):
            result = capture.request_observations()
    elif mode == 'legacy-internal-json':
        for _ in range(CALLS):
            result = _internal_filter(_legacy_request_observations(capture))
    else:
        for _ in range(CALLS):
            result = _internal_filter(_scoped_observations(capture))
    elapsed = time.perf_counter() - started
    return elapsed, result


def _child(args):
    optimized = args.mode in ('optimized', 'optimized-internal-view')
    capture = _capture(CASES[args.case], frozen=optimized)
    expected_capture = _capture(CASES[args.case], frozen=False)
    expected_public = _legacy_request_observations(expected_capture)
    expected_internal = _internal_filter(expected_public)
    _require(expected_public and expected_internal, 'fixture')
    if optimized:
        _validate_optimized(capture, expected_public, expected_internal)
    else:
        _validate_legacy(capture, expected_public, expected_internal)
    metadata_bytes = len(json.dumps(expected_public).encode('utf-8'))
    elapsed, result = _timed(capture, args.mode)
    expected = (expected_internal if args.mode in
                ('legacy-internal-json', 'optimized-internal-view')
                else expected_public)
    _require(result == expected, 'result-parity')
    return {'status': 'ok', 'case': args.case, 'mode': args.mode,
            'fixture_storage': 'frozen' if optimized else 'plain',
            'observations': len(capture._observations), 'returned': len(result),
            'metadata_bytes': metadata_bytes, 'calls': CALLS,
            'seconds': elapsed, 'ms_per_call': elapsed * 1000 / CALLS}


def _run_sample(case, mode, repetition):
    command = [sys.executable, '-m', 'scripts.benchmark_capture_metadata',
               '--child', '--case', case, '--mode', mode]
    row = {'case': case, 'mode': mode, 'repetition': repetition}
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=CHILD_TIMEOUT, check=False)
        if completed.returncode:
            row.update(status='child_failed', returncode=completed.returncode)
        else:
            result = json.loads(completed.stdout)
            _require(isinstance(result, dict) and result.get('case') == case
                     and result.get('mode') == mode, 'child-result')
            row.update(result)
    except subprocess.TimeoutExpired:
        row.update(status='timeout')
    except (ValueError, RuntimeError, OSError):
        row.update(status='invalid_result')
    print('METADATA_SAMPLE ' + json.dumps(row, sort_keys=True), flush=True)
    return row


def _summaries(rows):
    for case in CASES:
        for mode in MODES:
            group = [row for row in rows if row['case'] == case and row['mode'] == mode]
            ok = [row for row in group if row['status'] == 'ok']
            summary = {'case': case, 'mode': mode, 'ok': len(ok), 'attempted': len(group)}
            for metric in ('seconds', 'ms_per_call', 'observations', 'returned',
                           'metadata_bytes', 'calls'):
                values = [row[metric] for row in ok if row.get(metric) is not None]
                if values:
                    summary[metric + '_median'] = statistics.median(values)
                    summary[metric + '_max'] = max(values)
            yield summary


def _parent(args):
    from spt_desktop.runtime import PYTHON_PROFILES

    _require(platform.python_version() == PYTHON_PROFILES['production']
             and sys._is_gil_enabled(), 'python-profile')
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], check=True,
                            capture_output=True, text=True, timeout=10).stdout.strip()
    _require(commit == os.environ['BENCHMARK_SHA'], 'commit')
    cases = tuple(value for value in args.cases.split(',') if value)
    _require(cases and len(set(cases)) == len(cases) and set(cases) <= set(CASES), 'cases')
    output = args.output
    _require(output is not None and output.resolve().is_relative_to(
        Path(os.environ['RUNNER_TEMP']).resolve()), 'output')
    report = {'schema': 3, 'commit': commit, 'run_id': os.environ['GITHUB_RUN_ID'],
              'run_attempt': os.environ['GITHUB_RUN_ATTEMPT'], 'os': sys.platform,
              'python': platform.python_version(),
              'fixture': ('synthetic DetailJsonCapture observations with nested request metadata; '
                          'legacy arms use plain builtin DTOs, optimized arms use frozen ingress metadata'),
              'calls': CALLS, 'repetitions': REPETITIONS,
              'cases': list(cases), 'modes': list(MODES), 'rows': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    for case in cases:
        for mode in MODES:
            for repetition in range(1, REPETITIONS + 1):
                report['rows'].append(_run_sample(case, mode, repetition))
        report['summaries'] = list(_summaries(report['rows']))
        output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    lines = ['## Capture metadata benchmark', '',
             f"Commit: {commit}; OS: {sys.platform}; Python: {platform.python_version()}; "
             f"calls per sample: {CALLS}.", '',
             '| Case | Mode | OK | Median ms/call | Max ms/call | Median total s | Returned | Metadata bytes |',
             '|---|---|---:|---:|---:|---:|---:|---:|']

    def display(row, key, divisor=1):
        return f'{row[key] / divisor:.2f}' if key in row else '—'

    for row in report['summaries']:
        print('METADATA_SUMMARY ' + json.dumps(row, sort_keys=True), flush=True)
        lines.append('| ' + ' | '.join([
            row['case'], row['mode'], f"{row['ok']}/{row['attempted']}",
            display(row, 'ms_per_call_median'), display(row, 'ms_per_call_max'),
            display(row, 'seconds_median'), display(row, 'returned_median'),
            display(row, 'metadata_bytes_median')]) + ' |')
    lines += ['', 'Paired public and internal filtered reads validate equal output on identical metadata values.',
              'Legacy arms store plain builtin dict/list request metadata as before this change; optimized arms store frozen ingress metadata.',
              'Internal snapshots expose six fields with immutable request metadata and copied scalar status.',
              'Synthetic metadata excludes browser capture, portal values and private paths.']
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as stream:
        stream.write('\n'.join(lines) + '\n')
    return int(any(row['status'] != 'ok' for row in report['rows']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', default=','.join(CASES))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--case', choices=tuple(CASES))
    parser.add_argument('--mode', choices=MODES)
    args = parser.parse_args()
    _require(os.environ.get('GITHUB_ACTIONS') == 'true' and 'RUNNER_TEMP' in os.environ,
             'GitHub-hosted synthetic benchmark only')
    if args.child:
        _require(args.case is not None and args.mode is not None, 'child-arguments')
        try:
            result = _child(args)
        except (OSError, ValueError, RuntimeError, RecursionError, MemoryError) as error:
            result = {'status': 'refused', 'case': args.case, 'mode': args.mode,
                      'error_type': type(error).__name__}
        print(json.dumps(result, sort_keys=True), flush=True)
        return 0
    return _parent(args)


if __name__ == '__main__':
    raise SystemExit(main())
