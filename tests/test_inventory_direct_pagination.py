"""Exercise direct submitted-list reads against an independent browser traversal."""
import pytest

from support_isolated_browser import browser as browser
from test_json_inventory import synthetic_listing_browser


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


@pytest.mark.parametrize('defect,expected,reason', [
    (None, 'direct_api', 'exact_match'),
    ('ids', 'dom_fallback', 'body_digest_mismatch'),
    ('metadata', 'dom_fallback', 'body_digest_mismatch'),
    ('http', 'dom_fallback', 'request_failed'),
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


@pytest.mark.parametrize('invalid', [123, [], object(), 'bad\x00path'])
def test_invalid_optional_baseline_is_refused(invalid):
    from coretax_browser import _direct_baseline

    assert _direct_baseline(invalid, '0000000000000001', 2025, 'submission') is None


def test_direct_concurrency_skips_tail_through_batch_transport(browser, monkeypatch, tmp_path):
    from coretax_browser import collect_inventory

    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, _):
        baseline = collect_inventory(page, '0000000000000001', 2025, 'submission',
                                     tmp_path / 'baseline', direct_pagination_pilot=True)
    with synthetic_listing_browser(browser, monkeypatch, direct_pilot=True) as (page, metrics):
        fresh = collect_inventory(page, '0000000000000001', 2025, 'submission', tmp_path / 'fast',
                                  direct_pagination_baseline=baseline, direct_concurrency=2)
    assert fresh['inventory_complete'] is True
    assert [(row['record_id'], row['meta']) for row in fresh['records']] == [
        (row['record_id'], row['meta']) for row in baseline['records']]
    assert fresh['audit'][0]['direct_pagination'] == {
        'result': 'direct_api', 'pages': 1, 'reason': 'exact_match'}
    assert [request['First'] for request in metrics['pilot_requests']] == [2]
    assert [request['First'] for request in metrics['submitted_requests']] == [0]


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
    assert replies == [(2, {'status': 200, 'raw': '2'}), (4, {'status': 200, 'raw': '4'}),
                       (6, {'status': 200, 'raw': '6'})]


def test_direct_tail_replies_malformed_batch_degrades_to_item_failures():
    from coretax_browser import _direct_tail_replies

    def fetch_many(_requests):
        return {'unexpected': True}
    replies = list(_direct_tail_replies([2, 4], lambda first: {'First': first},
                                        None, fetch_many, 2, lambda: None))
    assert replies == [(2, None), (4, None)]


def test_direct_tail_replies_sequential_path_ignores_concurrency():
    from coretax_browser import _direct_tail_replies

    def fetch(request):
        return {'status': 200, 'raw': str(request['First'])}
    replies = list(_direct_tail_replies([2, 4], lambda first: {'First': first},
                                        fetch, None, 4, lambda: None))
    assert replies == [(2, {'status': 200, 'raw': '2'}), (4, {'status': 200, 'raw': '4'})]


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
