"""A portal-side informational rejection must be visible, not swallowed.

The corporate adapter marks an optional prefill endpoint's 400 as
``informational_failure`` on the retained event. Nothing read that flag, so a
COMPLETE record reached the operator with no hint the portal had refused a
lookup (live 30 Nov: ``getinfotin`` answered 400 ``NPWP tidak valid!`` on
record 1 of 2). These tests pin the diagnostic and its fixed enums; they do not
change eligibility, which stays exactly as the adapter decided.
"""
import json

import coretax_browser as browser
from spt_desktop import diagnostics as d


def records(root):
    return [json.loads(line) for file in sorted((root / 'logs').glob('diag-*.jsonl'))
            for line in file.read_text(encoding='utf-8').splitlines()]


def _decoded(events):
    return {'eligible': True, 'reason': 'verified_corporate_source_coverage',
            'sections': [], 'coverage': {'complete': True},
            'provenance': {'events': events}}


def test_informational_failure_is_recorded_with_fixed_enums(tmp_path):
    event = {'url': 'https://coretax.intranet.pajak.go.id/returnsheet/api/'
                    'prefillreturnsheet/getinfotin',
             'method': 'POST', 'status': 400, 'sequence': 17,
             'informational_failure': True}
    with d.session(tmp_path, 'worker') as log:
        browser._record_informational_failures(_decoded([event]))
        assert log.flush()

    rows = [row for row in records(tmp_path)
            if row['event'] == 'corporate.informational_failure']
    assert len(rows) == 1
    row = rows[0]
    assert row['informational_endpoint'] == 'getinfotin'
    assert row['informational_status'] == 'http_400'
    assert row['level'] == 'WARNING'
    # Value-free: the endpoint role and the status class only -- never the URL
    # or the portal's status text. The writer's own ``sequence`` counter is a
    # fixed key, not the response's.
    blob = json.dumps(row)
    assert 'coretax.intranet' not in blob and 'tidak valid' not in blob
    assert 'prefillreturnsheet' not in blob
    assert set(row) <= {'schema', 'timestamp', 'level', 'event', 'role', 'session_id',
                        'sequence', 'elapsed_ms', 'python', 'frozen', 'job_ref',
                        'build_commit', 'build_run_id', 'build_run_attempt',
                        'informational_endpoint', 'informational_status'}


def test_ordinary_events_record_nothing(tmp_path):
    """The healthy path stays silent."""
    events = [{'url': 'https://coretax.intranet.pajak.go.id/returnsheet/api/'
                      'loadcit/l9-table-1-grid', 'method': 'POST', 'status': 200,
               'sequence': 4}]
    with d.session(tmp_path, 'worker') as log:
        browser._record_informational_failures(_decoded(events))
        assert log.flush()
    assert not [row for row in records(tmp_path)
                if row['event'] == 'corporate.informational_failure']


def test_unknown_endpoint_degrades_to_other(tmp_path):
    """An unrecognised endpoint never widens the enum with arbitrary text."""
    event = {'url': 'https://coretax.intranet.pajak.go.id/returnsheet/api/whatever',
             'status': 400, 'informational_failure': True}
    with d.session(tmp_path, 'worker') as log:
        browser._record_informational_failures(_decoded([event]))
        assert log.flush()
    rows = [row for row in records(tmp_path)
            if row['event'] == 'corporate.informational_failure']
    assert [row['informational_endpoint'] for row in rows] == ['other']


def test_a_non_informational_400_is_not_reported(tmp_path):
    """Only the adapter's own flag authorizes the row; status alone does not."""
    event = {'url': 'https://coretax.intranet.pajak.go.id/returnsheet/api/'
                    'prefillreturnsheet/getinfotin', 'status': 400, 'sequence': 17}
    with d.session(tmp_path, 'worker') as log:
        browser._record_informational_failures(_decoded([event]))
        assert log.flush()
    assert not [row for row in records(tmp_path)
                if row['event'] == 'corporate.informational_failure']
def test_same_suffix_is_not_the_reviewed_lookup():
    assert browser._informational_endpoint(
        'https://coretax.intranet.pajak.go.id/returnsheet/api/loadcit/getinfotin') == 'other'
