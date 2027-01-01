"""Exercise direct submitted-list reads against an independent browser traversal."""
import json

import pytest

from coretax_browser import PortalAccessBlocked, SessionExpiring
from support_isolated_browser import browser as browser
from test_json_inventory import EXPECTED_META, api_row, synthetic_listing_browser


def _wide_listing(rows_count=7):
    """Default listing extended with same-period rows: three tail pages at page size 2."""
    rows = [api_row(), api_row('fixture-amend-001', 'Amendment 001')]
    rows += [api_row(f'fixture-extra-{ordinal:03d}') for ordinal in range(rows_count - 2)]
    displays = [dict(EXPECTED_META), {**EXPECTED_META, 'Model SPT': 'Amendment 001'}]
    displays += [dict(EXPECTED_META) for _ in range(rows_count - 2)]
    return rows, displays


@pytest.mark.parametrize('defect,reason,calls', [
    (None, 'exact_match', 2),
    ('order', 'order_mismatch', 1),
    ('ids', 'identifier_mismatch', 1),
    ('total', 'total_mismatch', 1),
    ('foreign_taxpayer', 'invalid_response', 1),
    ('status', 'invalid_response', 1),
    ('http', 'request_failed', 1),
    ('redirect', 'request_failed', 1),
])
def test_direct_pagination_preserves_browser_inventory(browser, monkeypatch, tmp_path, defect, reason, calls):
    from coretax_browser import collect_inventory

    with synthetic_listing_browser(browser, monkeypatch) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2024, 'period', tmp_path / 'baseline')
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True, pilot_defect=defect) as (page, metrics):
        result = collect_inventory(page, '0000000000000001', 2024, 'period', tmp_path / 'pilot',
                                   direct_pagination_pilot=True)

    assert result['inventory_complete'] is baseline['inventory_complete'] is True
    assert result['records'] == baseline['records']
    assert result['errors'] == baseline['errors'] == []
    assert 'direct_pagination_pilot' not in baseline['audit'][0]
    pilot = result['audit'][0]['direct_pagination_pilot']
    assert pilot == {'result': 'matched' if defect is None else 'dom_fallback',
                     'reason': reason, 'compared_pages': 2 if defect is None else 0}
    assert metrics['pilot_requests'] == metrics['submitted_requests'][:calls]
    assert all(request['isArchieved'] is False for request in metrics['pilot_requests'])
    assert metrics['detail_actions'] == metrics['unregistered_requests'] == 0


def test_direct_pagination_compares_each_effective_partition(browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory

    with synthetic_listing_browser(browser, monkeypatch, year_catalog=True,
                                   direct_pilot=True) as (page, metrics):
        result = collect_inventory(page, '0000000000000001', 2024, 'period', tmp_path,
                                   direct_pagination_pilot=True)

    assert result['inventory_complete'] is True
    assert [audit['direct_pagination_pilot']['compared_pages'] for audit in result['audit']] == [2, 1]
    assert metrics['pilot_requests'] == metrics['submitted_requests']
    assert [body['First'] for body in metrics['pilot_requests']] == [0, 2, 0]
    assert all(body['Filters'] for body in metrics['pilot_requests'])


def test_partial_browser_inventory_sends_no_direct_requests(browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory

    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, metrics):
        result = collect_inventory(page, '0000000000000001', 2024, 'period', tmp_path, max_pages=1,
                                   direct_pagination_pilot=True)
    assert result['inventory_complete'] is False
    assert result['audit'][0]['direct_pagination_pilot'] == {
        'result': 'not_compared', 'reason': 'baseline_partial', 'compared_pages': 0}
    assert metrics['pilot_requests'] == []


def test_direct_pagination_preserves_dom_metadata_fallback(browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory

    with synthetic_listing_browser(browser, monkeypatch, unknown=True,
                                   direct_pilot=True, pilot_defect='order') as (page, metrics):
        result = collect_inventory(page, '0000000000000001', 2024, 'period', tmp_path,
                                   direct_pagination_pilot=True)
    assert result['inventory_complete'] is True
    assert result['audit'][0]['used_source'] == 'dom-fallback'
    assert result['audit'][0]['direct_pagination_pilot']['reason'] == 'order_mismatch'
    assert [r['record_id'] for r in result['records']] == ['fixture-normal', 'fixture-amend-001']
    assert metrics['submitted_full_grid_reads'] >= 2


@pytest.mark.parametrize('page_request', [
    pytest.param('not-a-dict', id='not-object'),
    pytest.param({'First': '0'}, id='first-string'),
    pytest.param({'First': 0, 'Rows': '2'}, id='rows-string'),
    pytest.param({'First': 0, 'Rows': 2}, id='filters-missing'),
    pytest.param({'First': 0, 'Rows': 2, 'Filters': 'x'}, id='filters-not-list'),
    pytest.param({'First': 0, 'Rows': 2, 'Filters': ['x']}, id='filters-non-dict'),
])
def test_untrusted_page_request_falls_back_instead_of_raising(page_request):
    """The pilot only observes its request, so a bad shape must not abort the run."""
    from coretax_inventory import compare_direct_pagination

    def fetch(_request):
        return {'status': 200,
                'raw': '{"IsSuccessful": true, "Payload": {"TotalRecords": 2, "Data": []}}'}

    assert compare_direct_pagination([(page_request, 2, ('a', 'b'))], '0000000000000001', fetch) == {
        'result': 'dom_fallback', 'reason': 'invalid_response', 'compared_pages': 0}


def test_dgt_code_calibration_refuses_direct_tail_on_checksum_mismatch():
    """A portal checksum our function cannot reproduce refuses direct mode early."""
    from types import SimpleNamespace

    from coretax_browser import DirectTailVerification, ListObserver
    from coretax_portal_request import _dgt_code_matches, dgt_code

    # Vectors verified against live Coretax headers (see test_kkp_api.py).
    assert dgt_code('{}') == 'TwIAAA=='
    assert _dgt_code_matches('TwIAAA==', '{}')
    assert not _dgt_code_matches('TwIAAA==', '{ }')

    class Probe:
        def __init__(self):
            self.dgt_code_check = 'unobserved'

    def request_with(headers, body):
        # Calibration must read the checksum header by name only; the full
        # credential-bearing header dictionary is never transferred.
        def forbidden_all_headers():
            raise AssertionError('full header dictionary access is forbidden')

        return SimpleNamespace(all_headers=forbidden_all_headers,
                               header_value=lambda name: headers.get(name.lower()),
                               post_data=body)

    probe = Probe()
    ListObserver._calibrate_dgt_code(probe, request_with({'x-dgt-code': 'AAAA'}, '{}'))
    assert probe.dgt_code_check == 'mismatch'
    observer = SimpleNamespace(dgt_code_check='mismatch', check_cancel=lambda: None,
                               sequence=0, direct_concurrency=1)
    transport = SimpleNamespace(_observer=observer)
    verifier = DirectTailVerification(transport, scope=None, concurrency_bound=1,
                                       check_cancel=lambda: None)
    assert verifier.verify({}, None, None, None, 0, 0) == (None, 'dgt_code_mismatch')

    probe = Probe()
    ListObserver._calibrate_dgt_code(probe, request_with({'x-dgt-code': dgt_code('{}')}, '{}'))
    assert probe.dgt_code_check == 'verified'

    # Plain page traffic without the header never judges the gate.
    probe = Probe()
    ListObserver._calibrate_dgt_code(probe, request_with({}, '{}'))
    assert probe.dgt_code_check == 'unobserved'


@pytest.mark.parametrize('defect,expected,reason', [
    (None, 'direct_api', 'exact_match'),
    ('ids', 'dom_fallback', 'body_digest_mismatch'),
    ('metadata', 'dom_fallback', 'body_digest_mismatch'),
])
def test_verified_snapshot_can_skip_browser_next_or_fall_back(browser, monkeypatch, tmp_path, defect, expected, reason):
    from coretax_browser import collect_inventory

    baseline_dir = tmp_path / 'baseline'
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission', baseline_dir,
                                     direct_pagination_pilot=True)
    assert baseline['inventory_complete'] is True

    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True, pilot_defect=defect) as (page, metrics):
        fresh = collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                                  direct_pagination_baseline=baseline_dir / 'inventory.json')
    assert fresh['inventory_complete'] is True
    assert [(item['record_id'], item['meta']) for item in fresh['records']] == [
        (item['record_id'], item['meta']) for item in baseline['records']]
    audit = fresh['audit'][0]['direct_pagination']
    assert audit['result'] == expected
    assert audit['reason'] == reason
    assert [data['First'] for data in metrics['pilot_requests']] == [2]
    assert [data['First'] for data in metrics['submitted_requests']] == (
        [0] if expected == 'direct_api' else [0, 2])


def test_baseline_tail_403_blocks_capture_instead_of_dom_fallback(browser, monkeypatch, tmp_path):
    """A confirmed 403 on a direct tail read is an access refusal: the capture
    stops BLOCKED, it never degrades to DOM pagination (P1-E)."""
    import pytest as _pytest

    from coretax_browser import PortalAccessBlocked, collect_inventory

    baseline_dir = tmp_path / 'baseline'
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission', baseline_dir,
                                     direct_pagination_pilot=True)
    assert baseline['inventory_complete'] is True

    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True,
                                   pilot_defect='http') as (page, metrics):
        with _pytest.raises(PortalAccessBlocked):
            collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                              direct_pagination_baseline=baseline_dir / 'inventory.json')
    # The refused tail read was dispatched exactly once, before the refusal.
    assert [data['First'] for data in metrics['pilot_requests']] == [2]


def test_direct_inventory_rejects_incomplete_baseline(browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory

    invalid = tmp_path / 'invalid-inventory.json'
    invalid.write_text('{"inventory_complete":false}', encoding='utf-8')
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, metrics):
        result = collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'capture',
                                   direct_pagination_baseline=invalid)
    assert result['inventory_complete'] is True
    assert result['audit'][0]['direct_pagination'] == {
        'result': 'dom_fallback', 'pages': 0, 'reason': 'baseline_unavailable'}
    assert metrics['pilot_requests'] == []


@pytest.mark.parametrize('stale', [False, True])
def test_desktop_json_seeds_and_reuses_private_inventory(browser, monkeypatch, tmp_path, stale):
    from coretax_browser import collect_inventory
    from spt_desktop.job_maintenance import recent_direct_inventory

    hint = {'direct_pagination_auto': True}
    old = tmp_path / 'jobs' / ('a' * 32)
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, metrics):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission', old, **hint)
    assert baseline['inventory_complete'] is True
    assert baseline['audit'][0]['direct_pagination_pilot']['result'] == 'matched'
    assert [request['First'] for request in metrics['pilot_requests']] == [0, 2]

    fresh = tmp_path / 'jobs' / ('b' * 32)
    fresh.mkdir()
    assert recent_direct_inventory(tmp_path, fresh, '0000000000000002', 2025, 'submission') is None
    previous = recent_direct_inventory(tmp_path, fresh, '0000000000000001', 2025, 'submission')
    assert previous is not None
    assert previous['audit'][0]['direct_pagination_pilot']['result'] == 'matched'
    if stale:
        previous['records'][-1]['source_identity']['body_sha256'] = 'a' * 64
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, metrics):
        result = collect_inventory(page, '0000000000000001', 2025, 'submission', fresh,
                                   direct_pagination_baseline=previous, **hint)
    assert result['inventory_complete'] is True
    if stale:
        assert result['audit'][0]['direct_pagination'] == {
            'result': 'dom_fallback', 'pages': 0, 'reason': 'body_digest_mismatch'}
        assert result['audit'][0]['direct_pagination_pilot']['result'] == 'matched'
        assert [request['First'] for request in metrics['submitted_requests']] == [0, 2]
        assert [request['First'] for request in metrics['pilot_requests']] == [2, 0, 2]
    else:
        assert result['audit'][0]['direct_pagination'] == {
            'result': 'direct_api', 'pages': 1, 'reason': 'exact_match'}
        assert 'direct_pagination_pilot' not in result['audit'][0]
        assert [request['First'] for request in metrics['submitted_requests']] == [0]
        assert [request['First'] for request in metrics['pilot_requests']] == [2]


def test_pilot_free_multi_page_baseline_seeds_direct_tail(browser, monkeypatch, tmp_path):
    """A reconciled multi-page json capture without pilot proof still seeds the tail.

    Admission is not proof: the live page-one/head digest gate and every
    tail digest decide, and any mismatch returns to browser pagination.
    """
    from coretax_browser import collect_inventory

    rows, displays = _wide_listing()
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True,
                                   listing_rows=rows, listing_displays=displays) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission',
                                     tmp_path / 'baseline')
    assert baseline['inventory_complete'] is True
    assert 'direct_pagination_pilot' not in baseline['audit'][0]
    assert baseline['audit'][0]['used_source'] == 'json'
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True,
                                   listing_rows=rows, listing_displays=displays) as (page, metrics):
        fresh = collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                                  direct_pagination_baseline=baseline, direct_concurrency=2)
    assert fresh['inventory_complete'] is True
    assert fresh['audit'][0]['direct_pagination'] == {
        'result': 'direct_api', 'pages': 3, 'reason': 'exact_match'}
    assert [request['First'] for request in metrics['submitted_requests']] == [0]
    assert [request['First'] for request in metrics['pilot_requests']] == [2, 4, 6]


def test_pilot_free_cli_baseline_falls_back_on_live_mismatch(browser, monkeypatch, tmp_path):
    """Explicit CLI admission without pilot still verifies every tail page live."""
    from coretax_browser import collect_inventory

    rows, displays = _wide_listing()
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True,
                                   listing_rows=rows, listing_displays=displays) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission',
                                     tmp_path / 'baseline')
    assert baseline['inventory_complete'] is True
    assert 'direct_pagination_pilot' not in baseline['audit'][0]
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True,
                                   listing_rows=rows, listing_displays=displays,
                                   pilot_defect='ids', pilot_defect_offsets={4}) as (page, metrics):
        fresh = collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                                  direct_pagination_baseline=baseline)
    assert fresh['inventory_complete'] is True
    assert [(row['record_id'], row['meta']) for row in fresh['records']] == [
        (row['record_id'], row['meta']) for row in baseline['records']]
    assert fresh['audit'][0]['direct_pagination'] == {
        'result': 'dom_fallback', 'pages': 0, 'reason': 'body_digest_mismatch'}
    assert [request['First'] for request in metrics['submitted_requests']] == [0, 2, 4, 6]


def test_desktop_lookup_accepts_pilot_free_multi_page_and_persisted_catalog_facts(
        browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory
    from spt_desktop.job_maintenance import recent_direct_inventory
    from spt_desktop.job_maintenance import recent_catalog_facts

    rows, displays = _wide_listing()
    old = tmp_path / 'jobs' / ('c' * 32)
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True,
                                   listing_rows=rows, listing_displays=displays) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission', old)
    assert baseline['inventory_complete'] is True
    assert 'direct_pagination_pilot' not in baseline['audit'][0]
    fresh = tmp_path / 'jobs' / ('d' * 32)
    fresh.mkdir()
    previous = recent_direct_inventory(tmp_path, fresh, '0000000000000001', 2025, 'submission')
    assert previous is not None
    assert recent_direct_inventory(tmp_path, fresh, '0000000000000002', 2025, 'submission') is None

    # A single-page json capture never seeds a tail.
    single = tmp_path / 'jobs' / ('e' * 32)
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, _):
        collect_inventory(page, '0000000000000001', 2025, 'submission', single)
    newest = tmp_path / 'jobs' / ('f' * 32)
    newest.mkdir()
    # The wide baseline is older than the single-page job; lookup still
    # finds it within the bounded recent window.
    assert recent_direct_inventory(tmp_path, newest, '0000000000000001', 2025, 'submission') is not None

    # Persisted catalog facts round-trip through the private job lookup.
    facts = recent_catalog_facts(tmp_path, newest, 2025)
    assert facts is None  # No period-catalog run was seeded in this fixture.
    (old / 'period-catalog-cache.json').write_text(json.dumps({
        'filters': [{'PropertyName': 'TaxPeriodCode', 'MatchMode': 'contains',
                     'Value': '2025', 'CaseSensitive': True, 'AsString': False}],
        'year': 2025, 'catalog_sha256': 'a' * 64,
        'catalog_binding_sha256': 'b' * 64, 'catalog_checksum': 'synthetic',
        'catalog_expires': '2999-01-01T00:00:00Z'}), encoding='utf-8')
    found = recent_catalog_facts(tmp_path, newest, 2025)
    assert found is not None and found['year'] == 2025
    assert recent_catalog_facts(tmp_path, newest, 2024) is None


@pytest.mark.parametrize('invalid', [123, [], object(), 'bad\x00path'])
def test_invalid_optional_baseline_is_refused(invalid):
    from coretax_browser import _direct_baseline

    assert _direct_baseline(invalid, '0000000000000001', 2025, 'submission') is None


def test_direct_concurrency_skips_tail_through_batch_transport(browser, monkeypatch, tmp_path):
    from coretax_browser import ListObserver, collect_inventory

    rows, displays = _wide_listing()
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True, listing_rows=rows, listing_displays=displays) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission',
                                     tmp_path / 'baseline', direct_pagination_pilot=True)
    batches, singles = [], []
    original_batch = ListObserver._fetch_direct_pages
    original_single = ListObserver._fetch_direct_page

    def batch_spy(self, requests):
        batches.append([body['First'] for body in requests])
        return original_batch(self, requests)

    def single_spy(self, request):
        singles.append(request['First'])
        return original_single(self, request)

    monkeypatch.setattr(ListObserver, '_fetch_direct_pages', batch_spy)
    monkeypatch.setattr(ListObserver, '_fetch_direct_page', single_spy)
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True, listing_rows=rows, listing_displays=displays) as (page, metrics):
        fresh = collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                                  direct_pagination_baseline=baseline, direct_concurrency=2)
    assert fresh['inventory_complete'] is True
    assert [(row['record_id'], row['meta']) for row in fresh['records']] == [
        (row['record_id'], row['meta']) for row in baseline['records']]
    assert fresh['audit'][0]['direct_pagination'] == {
        'result': 'direct_api', 'pages': 3, 'reason': 'exact_match'}
    # Three tail pages fan out as two in-page batches; the sequential fetch is never used.
    assert batches == [[2, 4], [6]]
    assert singles == []
    assert [request['First'] for request in metrics['pilot_requests']] == [2, 4, 6]
    assert [request['First'] for request in metrics['submitted_requests']] == [0]


def test_direct_concurrency_discards_the_whole_staged_tail_on_one_mismatch(browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory

    rows, displays = _wide_listing()
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True, listing_rows=rows, listing_displays=displays) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission',
                                     tmp_path / 'baseline', direct_pagination_pilot=True)
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True, listing_rows=rows, listing_displays=displays,
                                   pilot_defect='ids', pilot_defect_offsets={4}) as (page, metrics):
        fresh = collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                                  direct_pagination_baseline=baseline, direct_concurrency=2)
    assert fresh['inventory_complete'] is True
    assert [(row['record_id'], row['meta']) for row in fresh['records']] == [
        (row['record_id'], row['meta']) for row in baseline['records']]
    # The mismatching second batch item discards the staged tail; the DOM path re-reads every page.
    assert fresh['audit'][0]['direct_pagination'] == {
        'result': 'dom_fallback', 'pages': 0, 'reason': 'body_digest_mismatch'}
    assert [request['First'] for request in metrics['pilot_requests']] == [2, 4]
    assert [request['First'] for request in metrics['submitted_requests']] == [0, 2, 4, 6]


def test_direct_concurrency_honors_stop_before_the_next_batch(browser, monkeypatch, tmp_path):
    from coretax_browser import ListObserver, _stage_verified_direct_page, collect_inventory

    rows, displays = _wide_listing()
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True, listing_rows=rows, listing_displays=displays) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission',
                                     tmp_path / 'baseline', direct_pagination_pilot=True)

    class FixtureStop(RuntimeError):
        pass

    batches = []
    staged = []
    original_batch = ListObserver._fetch_direct_pages
    original_stage = _stage_verified_direct_page

    def batch_spy(self, requests):
        batches.append([body['First'] for body in requests])
        return original_batch(self, requests)

    def stage_spy(*args, **kwargs):
        result = original_stage(*args, **kwargs)
        if result[1] is None:
            staged.append(True)
        return result

    monkeypatch.setattr(ListObserver, '_fetch_direct_pages', batch_spy)
    monkeypatch.setattr('coretax_browser._stage_verified_direct_page', stage_spy)

    def stop():
        if len(staged) >= 2:
            raise FixtureStop('Synthetic cancellation requested')

    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True, listing_rows=rows, listing_displays=displays) as (page, metrics):
        try:
            collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                              direct_pagination_baseline=baseline, direct_concurrency=2,
                              check_cancel=stop)
            stopped = False
        except FixtureStop:
            stopped = True
    assert stopped is True
    # The first batch was dispatched and staged; Stop fired before the second batch.
    assert batches == [[2, 4]]
    assert [request['First'] for request in metrics['pilot_requests']] == [2, 4]


def test_direct_tail_stage_refuses_pages_beyond_the_staged_byte_budget():
    from coretax_browser import _stage_verified_direct_page
    from coretax_inventory import DIRECT_BASELINE_MAX_BYTES

    reply = {'status': 200, 'raw': 'x' * (DIRECT_BASELINE_MAX_BYTES + 1)}
    added, reason = _stage_verified_direct_page(
        lambda: None, 0, [], 2, reply, size=2, total=4, taxpayer_id='0000000000000001',
        first_context={}, timezone='Asia/Jakarta', binding={}, query={'First': 2},
        staged=[], staged_bytes=0)
    # Per in-flight reply the page read is capped at 16 MiB (maxChars); the
    # staged tail across all replies is capped separately at 32 MiB.
    assert (added, reason) == (0, 'byte_budget')


def test_direct_concurrency_reports_sequential_refusal_reason(browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory

    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission',
                                     tmp_path / 'baseline', direct_pagination_pilot=True)
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True,
                                   pilot_defect='ids') as (page, metrics):
        fresh = collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                                  direct_pagination_baseline=baseline, direct_concurrency=2)
    assert fresh['inventory_complete'] is True
    assert fresh['audit'][0]['direct_pagination'] == {
        'result': 'dom_fallback', 'pages': 0, 'reason': 'body_digest_mismatch'}
    assert [request['First'] for request in metrics['pilot_requests']] == [2]
    assert [request['First'] for request in metrics['submitted_requests']] == [0, 2]


def test_direct_tail_replies_batches_in_request_order():
    from coretax_browser import _direct_tail_replies

    batches = []
    def fetch_many(requests):
        batches.append([request['First'] for request in requests])
        return [{'status': 200, 'raw': str(request['First'])} for request in requests]
    replies = list(_direct_tail_replies([2, 4, 6], lambda first: {'First': first},
                                        None, fetch_many, 2, lambda: None))
    assert batches == [[2, 4], [6]]
    assert replies == [[(2, {'status': 200, 'raw': '2'}), (4, {'status': 200, 'raw': '4'})],
                       [(6, {'status': 200, 'raw': '6'})]]


def test_direct_tail_replies_malformed_batch_degrades_to_item_failures():
    from coretax_browser import _direct_tail_replies

    def fetch_many(_requests):
        return {'unexpected': True}
    replies = list(_direct_tail_replies([2, 4], lambda first: {'First': first},
                                        None, fetch_many, 2, lambda: None))
    assert replies == [[(2, None), (4, None)]]


def test_direct_tail_replies_sequential_path_ignores_concurrency():
    from coretax_browser import _direct_tail_replies

    def fetch(request):
        return {'status': 200, 'raw': str(request['First'])}
    replies = list(_direct_tail_replies([2, 4], lambda first: {'First': first},
                                        fetch, None, 4, lambda: None))
    assert replies == [[(2, {'status': 200, 'raw': '2'})], [(4, {'status': 200, 'raw': '4'})]]


def test_direct_tail_replies_stop_between_batches():
    from coretax_browser import CaptureCancelled, _direct_tail_replies

    checks = []
    def check_cancel():
        checks.append(1)
        if len(checks) > 1:
            raise CaptureCancelled
    def fetch_many(requests):
        return [{'status': 200, 'raw': ''} for _ in requests]
    with pytest.raises(CaptureCancelled):
        list(_direct_tail_replies([2, 4, 6], lambda first: {'First': first},
                                  None, fetch_many, 2, check_cancel))
    assert len(checks) == 2


def _paced_observer(clock, check_cancel=None):
    from types import SimpleNamespace

    from coretax_browser import ListObserver

    dispatches = []

    def evaluate(_javascript, argument):
        dispatches.append(clock.now)
        # Sequential paced mode dispatches one in-page request per evaluate.
        assert len(argument['requests']) == 1
        return [{'status': 200, 'raw': 'page'}]

    document = SimpleNamespace(evaluate=evaluate)
    observer = SimpleNamespace(
        navigation_source='https://portal.example/returnsheet/api/loadcit/l3-table-b-grid',
        check_cancel=check_cancel or (lambda: None),
        _same_document=lambda: True,
        _document=document)
    return ListObserver, observer, dispatches


def test_fetch_direct_pages_paces_sequentially_when_rate_limited(monkeypatch):
    from coretax_portal_request import configure_max_rps
    from test_portal_request_retry import _FakeClock

    clock = _FakeClock()
    monkeypatch.setattr('coretax_portal_request.time', clock)
    configure_max_rps(1)
    ListObserver, observer, dispatches = _paced_observer(clock)
    try:
        replies = ListObserver._fetch_direct_pages(observer, ['b1', 'b2', 'b3', 'b4'])
    finally:
        configure_max_rps(0)
    assert len(replies) == 4
    assert len(dispatches) == 4
    # The ceiling bounds actual dispatch times: a 1 RPS bucket spaces the
    # four reads about one refill second apart instead of one simultaneous fan-out.
    gaps = [b - a for a, b in zip(dispatches, dispatches[1:])]
    assert all(gap >= 0.9 for gap in gaps), gaps


def test_fetch_direct_pages_stop_during_admission_wait(monkeypatch):
    from coretax_browser import CaptureCancelled
    from coretax_portal_request import configure_max_rps
    from test_portal_request_retry import _FakeClock

    clock = _FakeClock()
    monkeypatch.setattr('coretax_portal_request.time', clock)
    configure_max_rps(1)
    calls = []

    def check_cancel():
        calls.append(clock.now)
        # Pre-dispatch check (1), immediate first admission, then the second
        # read's admission wait slices: raise while waiting for tokens.
        if len(calls) >= 4:
            raise CaptureCancelled

    ListObserver, observer, dispatches = _paced_observer(clock, check_cancel)
    try:
        with pytest.raises(CaptureCancelled):
            ListObserver._fetch_direct_pages(observer, ['b1', 'b2', 'b3', 'b4'])
    finally:
        configure_max_rps(0)
    # Only the first read dispatched; Stop aborted the second admission wait.
    assert len(dispatches) == 1
    assert len(calls) >= 4


@pytest.mark.parametrize('terminal_reply,expected_reason', [
    ({'status': 401}, 'authorization_rejected'),
    ({'status': 403}, 'authorization_rejected'),
    ({'error': 'token_expired'}, 'token_expired'),
    ({'error': 'token'}, 'token_expired'),
])
def test_fetch_direct_pages_stops_on_terminal_and_preserves_refusal(
        monkeypatch, terminal_reply, expected_reason):
    """A confirmed 401/403/expiry stops paced dispatch; a later transport
    failure must not discard the already-received refusal (review P1)."""
    from types import SimpleNamespace

    from playwright.sync_api import Error as PlaywrightError

    from coretax_browser import ListObserver, _direct_failure_reason
    from coretax_portal_request import configure_max_rps
    from test_portal_request_retry import _FakeClock

    clock = _FakeClock()
    monkeypatch.setattr('coretax_portal_request.time', clock)
    configure_max_rps(1)
    evaluate_calls = []

    def evaluate(_javascript, argument):
        evaluate_calls.append(argument)
        # Paced sequential mode dispatches exactly one in-page request per call.
        assert len(argument['requests']) == 1
        if len(evaluate_calls) == 1:
            return [terminal_reply]
        # If the loop wrongly continues after a terminal refusal, the next read
        # hits a transport failure; the old code returned None and lost the
        # confirmed authorization/expiry outcome.
        raise PlaywrightError('synthetic later transport failure')

    document = SimpleNamespace(evaluate=evaluate)
    observer = SimpleNamespace(
        navigation_source='https://portal.example/returnsheet/api/loadcit/l3-table-b-grid',
        check_cancel=lambda: None,
        _same_document=lambda: True,
        _document=document)
    try:
        replies = ListObserver._fetch_direct_pages(observer, ['b1', 'b2', 'b3'])
    finally:
        configure_max_rps(0)

    # Exactly one dispatch: no request is sent after the terminal outcome.
    assert len(evaluate_calls) == 1
    # The terminal reply survives (not discarded to None); only the two
    # undispatched tail offsets are padded to align with the request list.
    assert isinstance(replies, list)
    assert len(replies) == 3
    assert replies[0] == terminal_reply
    assert replies[1:] == [None, None]
    # The preserved reply classifies as the terminal reason the verifier and
    # orchestration raise on (PortalAccessBlocked / SessionExpiring), so no DOM
    # fallback, paginator advance or page publication can follow.
    assert _direct_failure_reason(replies[0]) == expected_reason
    assert expected_reason in [_direct_failure_reason(r) for r in replies]


@pytest.mark.parametrize('bad', ['0', '5'])
def test_direct_concurrency_bounds_refused_before_browser(bad):
    import coretax

    with pytest.raises(SystemExit) as exc:
        coretax._main(['--direct-concurrency', bad])
    assert exc.value.code == 2


def test_non_jakarta_timezone_retains_browser_pagination(browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory

    scope = ('0000000000000001', 2025, 'submission')
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, _):
        baseline = collect_inventory(page, *scope, tmp_path / 'baseline', direct_pagination_pilot=True)
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True,
                                   timezone_id='Asia/Makassar') as (page, metrics):
        fresh = collect_inventory(page, *scope, tmp_path / 'fresh', direct_pagination_baseline=baseline)
    assert fresh['inventory_complete'] is True
    assert fresh['audit'][0]['direct_pagination'] == {
        'result': 'dom_fallback', 'pages': 0, 'reason': 'unsupported_date_rendering'}
    assert [r['record_id'] for r in fresh['records']] == [r['record_id'] for r in baseline['records']]
    assert metrics['pilot_requests'] == []
    assert [request['First'] for request in metrics['submitted_requests']] == [0, 2]


class _CannedReplyTransport:
    """Serve canned tail replies through the DirectTailVerification seam."""

    def __init__(self, replies):
        self.replies = replies
        self.single_calls = []
        self.batch_calls = []

    def fetch_one(self, query):
        self.single_calls.append(query['First'])
        return self.replies.get(query['First'])

    def fetch_many(self, queries):
        self.batch_calls.append([query['First'] for query in queries])
        return [self.replies.get(query['First']) for query in queries]


def _canned_direct_tail(row_count=5, *, page_size=2, sequence_base=7):
    """Build verified head, saved baseline and canned tail replies without a browser."""
    from test_json_inventory import TAXPAYER, context, encode

    from coretax_json import adapt_inventory_page

    rows = [api_row(f'fixture-extra-{ordinal:03d}') for ordinal in range(row_count)]
    request = {**context()['request'], 'Rows': page_size}
    replies, records = {}, []
    for first in range(0, row_count, page_size):
        body = encode({'IsSuccessful': True, 'Payload': {
            'Data': rows[first:first + page_size], 'TotalRecords': row_count}})
        page = first // page_size + 1
        page_context = {**context(), 'page': page, 'sequence': sequence_base + page,
                        'after_sequence': sequence_base + page - 1,
                        'request': {**request, 'First': first}}
        adapted = adapt_inventory_page(body, page_context)
        assert adapted['eligible'] is True
        for row in adapted['rows']:
            row['source_identity']['rendering'] = {
                'date_format': 'dd-MM-yyyy', 'timezone': 'Asia/Jakarta',
                'reference_source': 'bound-verified-browser-snapshot'}
        records.extend(adapted['rows'])
        if first:
            replies[first] = {'status': 200, 'raw': body.decode('utf-8')}
    response = {
        'direct_request': request, 'first': 0, 'total': row_count,
        'binding': {'response_url': context()['response_url'],
                    'frame_url': context()['frame_url'], 'method': 'POST'},
        'sequence': sequence_base, 'after_sequence': sequence_base - 1,
    }
    return {
        'rows': rows, 'records': records, 'replies': replies, 'response': response,
        'adapted': {'eligible': True, 'rows': [dict(row) for row in records[:page_size]]},
        'saved': (page_size, records),
        'source': {'url': context()['source_url'], 'label': 'SPT Dilaporkan'},
        'scope': ('0000000000000001', 2024, 'period', TAXPAYER),
        'sequence_base': sequence_base,
    }


def _verify_canned_tail(fixture, transport, *, concurrency_bound=1, check_cancel=lambda: None):
    from coretax_browser import DirectTailVerification

    verifier = DirectTailVerification(
        transport, scope=fixture['scope'], concurrency_bound=concurrency_bound,
        check_cancel=check_cancel)
    return verifier.verify(fixture['response'], fixture['adapted'], fixture['saved'],
                           fixture['source'], 100, fixture['sequence_base'])


def test_direct_tail_verification_stages_canned_tail_with_sequence_parity():
    fixture = _canned_direct_tail(row_count=5, page_size=2, sequence_base=7)
    transport = _CannedReplyTransport(fixture['replies'])
    staged, reason = _verify_canned_tail(fixture, transport)
    assert reason == 'exact_match'
    assert [(page['first'], page['sequence']) for page, _ in staged] == [(2, 8), (4, 9)]
    assert transport.single_calls == [2, 4]
    assert transport.batch_calls == []
    assert [row['record_id'] for page, projected in staged for row in projected['rows']] == [
        'fixture-extra-002', 'fixture-extra-003', 'fixture-extra-004']
    # Projected evidence carries the same sequence as its staged page.
    for page, projected in staged:
        assert all(row['source_identity']['sequence'] == page['sequence']
                   for row in projected['rows'])


def test_direct_tail_verification_degrades_malformed_reply_to_invalid_response():
    from hashlib import sha256

    fixture = _canned_direct_tail(row_count=5, page_size=2)
    malformed = b'{"IsSuccessful": true, "Payload":'
    # The baseline expected row carries the malformed body's digest, so the
    # verifier reaches parsing and owns the fixed degradation.
    for record in fixture['records'][2:4]:
        record['source_identity']['body_sha256'] = sha256(malformed).hexdigest()
    fixture['replies'][2]['raw'] = malformed.decode('utf-8')
    transport = _CannedReplyTransport(fixture['replies'])
    staged, reason = _verify_canned_tail(fixture, transport)
    assert (staged, reason) == (None, 'invalid_response')
    assert transport.single_calls == [2]


def test_direct_tail_verification_discards_whole_tail_on_one_bad_page():
    from hashlib import sha256
    from test_json_inventory import encode

    fixture = _canned_direct_tail(row_count=5, page_size=2)
    wrong = encode({'IsSuccessful': True, 'Payload': {
        'Data': [api_row('fixture-wrong-004')], 'TotalRecords': 5}})
    for record in fixture['records'][4:5]:
        record['source_identity']['body_sha256'] = sha256(wrong).hexdigest()
    fixture['replies'][4]['raw'] = wrong.decode('utf-8')
    transport = _CannedReplyTransport(fixture['replies'])
    staged, reason = _verify_canned_tail(fixture, transport)
    # The first tail page was already staged; one bad later page rejects all of it.
    assert (staged, reason) == (None, 'page_identity_mismatch')
    assert transport.single_calls == [2, 4]


def test_direct_tail_verification_batches_tail_with_bounded_concurrency():
    fixture = _canned_direct_tail(row_count=7, page_size=2)
    transport = _CannedReplyTransport(fixture['replies'])
    staged, reason = _verify_canned_tail(fixture, transport, concurrency_bound=2)
    assert reason == 'exact_match'
    assert transport.batch_calls == [[2, 4], [6]]
    assert transport.single_calls == []
    assert [(page['first'], page['sequence']) for page, _ in staged] == [(2, 8), (4, 9), (6, 10)]


def test_direct_tail_verification_clamps_concurrency_bound():
    fixture = _canned_direct_tail(row_count=11, page_size=2)
    transport = _CannedReplyTransport(fixture['replies'])
    staged, reason = _verify_canned_tail(fixture, transport, concurrency_bound=9)
    assert reason == 'exact_match'
    assert len(staged) == 5
    assert transport.batch_calls == [[2, 4, 6, 8], [10]]


def test_direct_tail_verification_honors_stop_before_next_batch(monkeypatch):
    from coretax_browser import CaptureCancelled, _stage_verified_direct_page

    fixture = _canned_direct_tail(row_count=7, page_size=2)
    transport = _CannedReplyTransport(fixture['replies'])
    staged_pages = []

    def stage_spy(*args, **kwargs):
        result = _stage_verified_direct_page(*args, **kwargs)
        if result[1] is None:
            staged_pages.append(True)
        return result

    monkeypatch.setattr('coretax_browser._stage_verified_direct_page', stage_spy)

    def check_cancel():
        if len(staged_pages) >= 2:
            raise CaptureCancelled

    with pytest.raises(CaptureCancelled):
        _verify_canned_tail(fixture, transport, concurrency_bound=2, check_cancel=check_cancel)
    assert transport.batch_calls == [[2, 4]]


def test_direct_tail_verification_preserves_ownership_failures():
    fixture = _canned_direct_tail(row_count=5, page_size=2)

    class OwnershipChanged(RuntimeError):
        pass

    class _OwnershipTransport:
        def fetch_one(self, query):
            raise OwnershipChanged('Return-list document or request ownership changed; refusing capture')

        def fetch_many(self, queries):
            raise OwnershipChanged('Return-list document or request ownership changed; refusing capture')

    with pytest.raises(OwnershipChanged):
        _verify_canned_tail(fixture, _OwnershipTransport())


@pytest.mark.parametrize('reply,reason', [
    ({'error': 'token_expired'}, 'token_expired'),
    ({'status': 401}, 'authorization_rejected'),
])
def test_direct_tail_session_and_access_failures_stop_the_tail(reply, reason):
    """Expiry or a confirmed 401/403 ends the tail at the dispatch outcome."""
    fixture = _canned_direct_tail(row_count=5, page_size=2, sequence_base=7)
    transport = _CannedReplyTransport({**fixture['replies'], 2: reply})
    staged, tail_reason = _verify_canned_tail(fixture, transport)
    assert staged is None and tail_reason == reason
    assert transport.single_calls == [2]


class _StageObserver:
    """Minimal observer seam for _stage_inventory_direct_tail."""

    def __init__(self):
        self.request_filter = None
        self.check_cancel = lambda: None
        self.sequence = 5
        self.state_checked = False

    def direct_requests(self):
        import contextlib
        return contextlib.nullcontext()

    def _check_state(self):
        self.state_checked = True


@pytest.mark.parametrize('reason,error', [
    ('token_expired', SessionExpiring),
    ('authorization_rejected', PortalAccessBlocked),
])
def test_stage_inventory_direct_tail_raises_before_any_page_write(monkeypatch, reason, error):
    import contextlib

    from coretax_browser import _stage_inventory_direct_tail

    class _StubVerifier:
        def __init__(self, _transport, **_kwargs):
            pass

        def verify(self, *_args):
            return None, reason

    monkeypatch.setattr('coretax_browser.DirectTailVerification', _StubVerifier)
    observer = _StageObserver()
    staged_input = [('kept', None)]
    with pytest.raises(error):
        _stage_inventory_direct_tail(
            observer, {}, {'eligible': True}, '0000000000000001', 2024, 'period', 'TAXPAYER',
            {'url': 'https://coretax.example/returnsheets', 'label': 'SPT Dilaporkan'},
            (2, []), 100, contextlib.ExitStack(), {'total': 5}, 0, staged_input)
    # The dispatch outcome unwinds before the paginator or state check runs.
    assert not observer.state_checked


def test_stage_inventory_direct_tail_keeps_staged_on_verified_tail(monkeypatch):
    import contextlib

    from coretax_browser import _stage_inventory_direct_tail

    class _StubVerifier:
        def __init__(self, _transport, **_kwargs):
            pass

        def verify(self, *_args):
            return [('page', None)], 'exact_match'

    monkeypatch.setattr('coretax_browser.DirectTailVerification', _StubVerifier)
    observer = _StageObserver()
    staged = _stage_inventory_direct_tail(
        observer, {}, {'eligible': True}, '0000000000000001', 2024, 'period', 'TAXPAYER',
        {'url': 'https://coretax.example/returnsheets', 'label': 'SPT Dilaporkan'},
        (2, []), 100, contextlib.ExitStack(), {'total': 5, 'direct_pagination': {}}, 0, None)
    assert staged == [('page', None)]
    assert observer.state_checked


def test_calibration_only_for_admitted_same_navigation_post():
    """A foreign or stale request must never set the checksum verdict."""
    from types import SimpleNamespace

    from coretax_browser import ORIGIN, ListObserver
    from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
    from coretax_portal_request import dgt_code

    page = SimpleNamespace(url=ORIGIN + '/returnsheets/id-ID/ereturnsheets/0000000000000001',
                           main_frame=object())
    page.on = lambda *args: None
    document = SimpleNamespace(evaluate=lambda expression: True)
    page.evaluate_handle = lambda script: document
    observer = ListObserver(page)

    def request_for(taxpayer, headers, body):
        return SimpleNamespace(
            resource_type='xhr', frame=page.main_frame, url=ORIGIN + '/returnsheet/api/returnsheetssubmitted',
            method='POST', header_value=lambda name: headers.get(name.lower()),
            post_data=body, post_data_json=lambda: json.loads(body))

    posted = '{"%s":"0000000000000001","First":0,"Rows":10,"Filters":[]}' % TAXPAYER_AGGREGATE_FIELD
    foreign = '{"%s":"0000000000000002","First":0,"Rows":10,"Filters":[]}' % TAXPAYER_AGGREGATE_FIELD
    source = ORIGIN + '/returnsheets/id-ID/ereturnsheets/0000000000000001'

    # Stale: navigation not yet committed — no admission, no calibration.
    observer.begin_navigation(source)
    observer.on_request(request_for('0000000000000001', {}, posted))
    assert observer.dgt_code_check == 'unobserved' and not observer.pending

    # Committed but foreign taxpayer: navigation fails, verdict untouched.
    observer._bind_navigation_document(observer._navigation_attempt)
    observer.on_request(request_for('0000000000000002', {'x-dgt-code': 'AAAA'}, foreign))
    assert observer.dgt_code_check == 'unobserved'
    assert observer.navigation_failed

    # Fresh same-navigation, same-taxpayer POST: calibration runs.
    observer2 = ListObserver(page)
    observer2.begin_navigation(source)
    observer2._bind_navigation_document(observer2._navigation_attempt)
    observer2.on_request(request_for(
        '0000000000000001', {'x-dgt-code': dgt_code(posted)}, posted))
    assert observer2.dgt_code_check == 'verified' and observer2.pending

    # An admitted POST with a wrong checksum latches the mismatch.
    observer3 = ListObserver(page)
    observer3.begin_navigation(source)
    observer3._bind_navigation_document(observer3._navigation_attempt)
    observer3.on_request(request_for(
        '0000000000000001', {'x-dgt-code': 'AAAA'}, posted))
    assert observer3.dgt_code_check == 'mismatch'


def test_response_during_checksum_header_read_keeps_admitted_request_custody():
    """A reentrant response must find its request already in pending custody."""
    from types import SimpleNamespace

    from coretax_browser import ORIGIN, ListObserver
    from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
    from coretax_portal_request import dgt_code

    source = ORIGIN + '/returnsheets/id-ID/ereturnsheets/0000000000000001'
    endpoint = ORIGIN + '/returnsheet/api/returnsheetssubmitted'
    page = SimpleNamespace(url=source, main_frame=object(), on=lambda *args: None)
    document = SimpleNamespace(evaluate=lambda expression: True)
    page.evaluate_handle = lambda script: document
    observer = ListObserver(page)
    observer.begin_navigation(source)
    observer._bind_navigation_document(observer._navigation_attempt)

    posted = json.dumps({TAXPAYER_AGGREGATE_FIELD: '0000000000000001',
                         'First': 0, 'Rows': 10, 'Filters': []})
    payload = {'IsSuccessful': True, 'Payload': {
        'Data': [{'RecordId': 'fixture-record'}], 'TotalRecords': 1}}
    response = SimpleNamespace(
        url=endpoint, headers={'content-type': 'application/json'}, status=200,
        json=lambda: payload)
    request = SimpleNamespace(
        resource_type='xhr', frame=page.main_frame, url=endpoint, method='POST',
        post_data=posted, post_data_json=lambda: json.loads(posted))
    response.request = request

    def header_value(name):
        # Playwright pumps events while the actual-header RPC waits.
        observer.on_response(response)
        return dgt_code(posted) if name == 'x-dgt-code' else None

    request.header_value = header_value
    observer.on_request(request)
    assert observer.dgt_code_check == 'verified'
    assert observer.sequence == 1 and observer.latest['total'] == 1
    assert not observer.pending


def test_direct_failure_reason_classifies_403_as_authorization_rejected():
    from coretax_browser import _direct_failure_reason

    assert _direct_failure_reason({'status': 403}) == 'authorization_rejected'
    assert _direct_failure_reason({'status': 401}) == 'authorization_rejected'
    assert _direct_failure_reason({'error': 'token_expired'}) == 'token_expired'
    assert _direct_failure_reason({'status': 503}) == 'request_failed'


def test_mixed_batch_surfaces_terminal_auth_behind_ordinary_defect():
    """A 401 later in an already-dispatched batch must not hide behind an
    earlier ordinary defect: the terminal reason wins and stops the tail."""
    fixture = _canned_direct_tail(row_count=7, page_size=2)
    # Page at First=2 fails the ordinary digest gate; First=4 (same batch at
    # concurrency 2) is the portal's authorization refusal.
    fixture['replies'][2] = {'status': 200, 'raw': '{"IsSuccessful": true}'}
    fixture['replies'][4] = {'status': 401}
    transport = _CannedReplyTransport(fixture['replies'])
    staged, reason = _verify_canned_tail(fixture, transport, concurrency_bound=2)
    assert (staged, reason) == (None, 'authorization_rejected')
    assert transport.batch_calls == [[2, 4]]

    # The same batch with a token error reports the expiry instead.
    fixture = _canned_direct_tail(row_count=7, page_size=2)
    fixture['replies'][2] = {'status': 200, 'raw': '{"IsSuccessful": true}'}
    fixture['replies'][4] = {'error': 'token_expired'}
    transport = _CannedReplyTransport(fixture['replies'])
    staged, reason = _verify_canned_tail(fixture, transport, concurrency_bound=2)
    assert (staged, reason) == (None, 'token_expired')

    # Without a terminal outcome the ordinary defect still degrades.
    fixture = _canned_direct_tail(row_count=7, page_size=2)
    fixture['replies'][2] = {'status': 200, 'raw': '{"IsSuccessful": true}'}
    fixture['replies'][4] = {'status': 503}
    transport = _CannedReplyTransport(fixture['replies'])
    staged, reason = _verify_canned_tail(fixture, transport, concurrency_bound=2)
    assert (staged, reason) == (None, 'body_digest_mismatch')
