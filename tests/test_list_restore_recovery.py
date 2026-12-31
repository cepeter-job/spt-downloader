"""Bounded missing-list response recovery through the public detail collector."""
from copy import deepcopy
import json

import pytest

import coretax_browser as driver
from support_browser_protocol import (
    DETAIL_URL, LIST_URL, TAXPAYER, SourcePage, response, run_fixture, capture_failures, write_checkpoint,
)


class MissingListPage(SourcePage):
    def __init__(self, *, recover=True, replay=None):
        super().__init__()
        self.recover, self.replay = recover, replay
        self.timed_out = False

    def goto(self, url, **kwargs):
        self.commit_navigation(url)
        if self.recover and len(self.navigated) == 2:
            self.emit_grid_response(self.replay or response())


@pytest.fixture
def collector(monkeypatch):
    captured = []
    monkeypatch.setattr(driver, 'wait_idle', lambda page, **kwargs: None)
    original = driver.ListObserver.wait

    def immediate(self, after, timeout=45):
        try:
            return original(self, after, timeout=0)
        except RuntimeError:
            self.page.timed_out = True
            raise

    monkeypatch.setattr(driver.ListObserver, 'wait', immediate)

    def capture(page, **kwargs):
        captured.append(page.url)
        return {'sections': [{'name': 'SYNTHETIC', 'fields': [], 'tables': []}],
                'capture_complete': True, 'errors': []}

    monkeypatch.setattr(driver, 'capture_detail', capture)
    return captured


@pytest.fixture
def observed_failures(monkeypatch):
    return capture_failures(monkeypatch)


def test_missing_initial_list_response_retries_once_then_captures(tmp_path, collector):
    page = MissingListPage()
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert result['complete'], result['errors']
    assert page.navigated == [LIST_URL, LIST_URL]
    assert collector == [DETAIL_URL]
    assert result['records'][0]['capture_complete']
    assert not any(page.listeners.values())


def test_second_missing_list_response_stays_partial_without_third_navigation(tmp_path, collector, observed_failures):
    page = MissingListPage(recover=False)
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert page.navigated == [LIST_URL, LIST_URL]
    assert not result['complete'] and not result['records'][0]['capture_complete']
    assert result['records'][0]['sections'] == []
    assert len(result['errors']) == 1 and result['errors'][0]['message'] == 'capture_failed'
    assert any('No verifiable' in str(error) for error in observed_failures)
    assert collector == []


def test_retry_requires_a_new_marker_and_cannot_reuse_previous_response(tmp_path, collector):
    class StalePage(MissingListPage):
        def on(self, name, callback):
            super().on(name, callback)
            if name == 'response':
                callback(response())  # Before the first navigation's marker.

    page = StalePage(recover=False)
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert not result['complete']
    assert page.navigated == [LIST_URL, LIST_URL]
    assert collector == []


def test_retry_response_still_requires_the_selected_record(tmp_path, collector, observed_failures):
    page = MissingListPage(replay=response([{'RecordId': 'synthetic-other-record'}]))
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert page.navigated == [LIST_URL, LIST_URL]
    assert not result['complete']
    assert result['errors'][0]['message'] == 'capture_failed'
    assert any('Inventoried SPT' in str(error) for error in observed_failures)
    assert collector == []


def test_stop_after_timeout_prevents_retry_or_capture(tmp_path, collector):
    page = MissingListPage()

    def cancel():
        if page.timed_out:
            raise driver.CaptureCancelled()

    with pytest.raises(driver.CaptureCancelled):
        driver.collect_details(page, run_fixture(), tmp_path, check_cancel=cancel)
    assert page.navigated == [LIST_URL]
    assert collector == []


@pytest.mark.parametrize('changed_url', [
    LIST_URL.replace(TAXPAYER, 'synthetic-other-taxpayer'),
    driver.ORIGIN + '/returnsheets/id-ID/auth-callback',
    'https://untrusted.invalid/returnsheets/id-ID/submitted-returnsheets/' + TAXPAYER,
    LIST_URL.replace('/submitted-', '/archived-'),
    LIST_URL + '?synthetic-unreviewed-query=1',
])
def test_changed_owner_during_missing_wait_is_not_hidden_by_retry(tmp_path, collector, monkeypatch, changed_url):
    original = driver.ListObserver.wait

    def redirected(self, after, timeout=45):
        self.page.url = changed_url
        return original(self, after, timeout)

    monkeypatch.setattr(driver.ListObserver, 'wait', redirected)
    page = MissingListPage()
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert page.navigated == [LIST_URL]
    assert not result['complete'] and collector == []


@pytest.mark.parametrize('changes', [{'successful': False}, {'status': 403}, {'status': 500}])
def test_unsuccessful_list_response_is_not_a_retryable_timeout(tmp_path, collector, changes, observed_failures):
    class FailedPage(SourcePage):
        def goto(self, url, **kwargs):
            self.commit_navigation(url)
            self.emit_grid_response(response(**changes))

    page = FailedPage()
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert page.navigated == [LIST_URL]
    assert not result['complete'] and collector == []
    assert result['errors'][0]['message'] == 'capture_failed'
    assert any('unsuccessful' in str(error) for error in observed_failures)


@pytest.mark.parametrize('fault', ['foreign_request', 'extra_commit', 'pending_overflow'])
def test_changed_or_unbounded_document_requests_never_authorize_view(tmp_path, collector, fault, observed_failures):
    class ChangedPage(SourcePage):
        def goto(self, url, **kwargs):
            self.commit_navigation(url)
            if fault == 'extra_commit':
                self.replace_document()
            else:
                for _ in range(129 if fault == 'pending_overflow' else 1):
                    item = response()
                    item.request.frame = self.main_frame
                    if fault == 'foreign_request':
                        item.request.post_data_json['TaxpayerAggregateIdentifier'] = 'synthetic-other-taxpayer'
                    self.emit('request', item.request)
            self.emit_grid_response(response())

    page = ChangedPage()
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert page.navigated == [LIST_URL]
    assert not result['complete'] and collector == []
    assert result['errors'][0]['message'] == 'capture_failed'
    assert any('ownership' in str(error) for error in observed_failures)
    assert not any(page.listeners.values())


@pytest.mark.parametrize('failure', [RuntimeError('synthetic navigation failure'),
                                    driver.JsonSafetyError('synthetic binding contradiction')])
def test_other_restore_failure_is_not_retried(tmp_path, collector, failure):
    class FailedPage(SourcePage):
        def goto(self, url, **kwargs):
            self.navigated.append(url)
            raise failure

    page = FailedPage()
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert page.navigated == [LIST_URL]
    assert not result['complete'] and collector == []


@pytest.mark.parametrize('starts_during_retry', [False, True])
@pytest.mark.parametrize('finishes_after_commit', [False, True])
def test_late_old_document_request_cannot_satisfy_retry(tmp_path, collector, starts_during_retry, finishes_after_commit):
    class LatePage(MissingListPage):
        def __init__(self):
            super().__init__(recover=False)
            self.main_frame = self
            self.late = response()
            self.late.request.frame = self

        def goto(self, url, **kwargs):
            self.navigated.append(url)
            self.url = url
            if len(self.navigated) == 1:
                self.emit('framenavigated', self.main_frame)
                if not starts_during_retry:
                    self.emit('request', self.late.request)
            else:
                # The previous document can finish/start work before replacement.
                if starts_during_retry:
                    self.emit('request', self.late.request)
                if not finishes_after_commit:
                    self.emit('response', self.late)
                self.emit('framenavigated', self.main_frame)
                if finishes_after_commit:
                    self.emit('response', self.late)
                # No qualifying request is made by the replacement document.

    page = LatePage()
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert page.navigated == [LIST_URL, LIST_URL]
    assert not result['complete'] and collector == []
    assert result['records'][0]['sections'] == []


@pytest.mark.parametrize('kind', ['html403', 'html500', 'unsuccessful_without_payload'])
@pytest.mark.parametrize('later_success', [False, True])
def test_owned_error_envelope_without_rows_does_not_retry(tmp_path, collector, kind, later_success, observed_failures):
    class ErrorPage(SourcePage):
        def goto(self, url, **kwargs):
            self.navigated.append(url)
            self.url = url
            self.main_frame = self
            self.emit('framenavigated', self.main_frame)
            failed = response()
            failed.request.frame = self
            self.emit('request', failed.request)
            if kind.startswith('html'):
                failed.status = int(kind[4:])
                failed.headers = {'content-type': 'text/html'}
                failed.json = lambda: (_ for _ in ()).throw(ValueError('not JSON'))
            else:
                failed.json = lambda: {'IsSuccessful': False, 'Payload': None}
            self.emit('response', failed)
            if later_success:
                self.emit_grid_response(response())

    page = ErrorPage()
    result = driver.collect_details(page, run_fixture(), tmp_path)
    assert page.navigated == [LIST_URL]
    assert not result['complete'] and collector == []
    assert result['errors'][0]['message'] == 'capture_failed'
    assert any('unsuccessful' in str(error) for error in observed_failures)


@pytest.mark.parametrize('failure_type', [KeyboardInterrupt, driver.CaptureCancelled, driver.PortalAccessBlocked])
@pytest.mark.parametrize('broken', ['observer', 'route', 'both'])
def test_interrupted_second_restore_preserves_primary_and_completed_checkpoint(
        tmp_path, monkeypatch, collector, failure_type, broken):
    run = run_fixture()
    second = deepcopy(run['records'][0])
    second.update(key='fixture-key-two', record_id='fixture-record-two', list_filter={'synthetic': True})
    run['records'].append(second)
    write_checkpoint(tmp_path, run['records'][0])
    first = tmp_path / 'returns' / '0001.json'
    before = first.read_bytes()
    primary = failure_type('SYNTHETIC PRIMARY FAILURE')
    closed, warnings = [], []
    original_close = driver.ListObserver.close
    original_record = driver.diagnostics.record

    class Route:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            closed.append('route')
            if broken in ('route', 'both'):
                raise driver.PlaywrightError('SYNTHETIC ROUTE TEARDOWN')

    def close(observer):
        closed.append('observer')
        original_close(observer)
        if broken in ('observer', 'both'):
            raise driver.PlaywrightError('SYNTHETIC LISTENER TEARDOWN')

    def restore(*args, **kwargs):
        raise primary

    def record(event, **fields):
        if event == 'operation.failed' and fields.get('level') == 'WARNING':
            warnings.append(fields['error'])
        return original_record(event, **fields)

    monkeypatch.setattr(driver, 'InventoryFilterRoute', Route)
    monkeypatch.setattr(driver, '_restore_inventory_page', restore)
    monkeypatch.setattr(driver.ListObserver, 'close', close)
    monkeypatch.setattr(driver.diagnostics, 'record', record)
    page = SourcePage()
    with pytest.raises(failure_type) as raised:
        driver.collect_details(page, run, tmp_path)
    assert raised.value is primary
    assert closed == ['observer', 'route']
    assert len(warnings) == (2 if broken == 'both' else 1)
    assert all(isinstance(error, driver.PlaywrightError) for error in warnings)
    assert first.read_bytes() == before
    assert run['records'][0]['capture_complete'] is True
    assert not run['complete'] and not run['records'][1]['capture_complete']
    saved = json.loads((tmp_path / 'run.json').read_bytes())
    assert not saved['complete'] and not saved['records'][1]['capture_complete']
    assert not any(page.listeners.values())
    assert collector == []


@pytest.mark.parametrize('primary_type', [driver.JsonSafetyError, OSError, RuntimeError, SystemExit, GeneratorExit])
def test_fatal_checkpoint_read_is_not_masked_by_cleanup(tmp_path, monkeypatch, collector, primary_type):
    run = run_fixture()
    write_checkpoint(tmp_path, run['records'][0])
    path = tmp_path / 'returns' / '0001.json'
    before = path.read_bytes()
    primary = primary_type('SYNTHETIC FATAL CHECKPOINT FAILURE')
    closed = []

    def reject(*args, **kwargs):
        raise primary

    def close(observer):
        closed.append('observer')
        raise driver.PlaywrightError('SYNTHETIC LISTENER TEARDOWN')

    class Stack(driver.ExitStack):
        def close(self):
            closed.append('route')
            raise driver.PlaywrightError('SYNTHETIC ROUTE TEARDOWN')

    monkeypatch.setattr(driver, 'read_detail_checkpoint', reject)
    monkeypatch.setattr(driver.ListObserver, 'close', close)
    monkeypatch.setattr(driver, 'ExitStack', Stack)
    with pytest.raises(primary_type) as raised:
        driver.collect_details(SourcePage(), run, tmp_path)
    assert raised.value is primary
    assert closed == ['observer', 'route']
    assert path.read_bytes() == before and not run['complete']
    assert collector == []


@pytest.mark.parametrize('broken', ['observer', 'route'])
@pytest.mark.parametrize('caller_handling_error', [False, True])
def test_cleanup_failure_prevents_completion_after_successful_capture(
        tmp_path, monkeypatch, collector, broken, caller_handling_error):
    run = run_fixture()
    primary = driver.PlaywrightError('SYNTHETIC TEARDOWN FAILURE')
    closed = []
    original_close = driver.ListObserver.close

    def close(observer):
        closed.append('observer')
        original_close(observer)
        if broken == 'observer':
            raise primary

    class Stack(driver.ExitStack):
        def close(self):
            closed.append('route')
            super().close()
            # First close switches inventory groups; only fail the final close.
            if broken == 'route' and closed.count('route') == 2:
                raise primary

    monkeypatch.setattr(driver.ListObserver, 'close', close)
    monkeypatch.setattr(driver, 'ExitStack', Stack)
    def collect():
        if caller_handling_error:
            try:
                raise RuntimeError('SYNTHETIC UNRELATED CALLER FAILURE')
            except RuntimeError:
                return driver.collect_details(SourcePage(), run, tmp_path)
        return driver.collect_details(SourcePage(), run, tmp_path)

    with pytest.raises(driver.PlaywrightError) as raised:
        collect()
    assert raised.value is primary
    assert closed == ['route', 'observer', 'route']
    assert collector == [DETAIL_URL]
    assert not run['complete']


@pytest.mark.parametrize('refusal_type', [driver.PortalAccessBlocked, driver.JsonSafetyError])
@pytest.mark.parametrize('active_type', [None, KeyboardInterrupt, RuntimeError])
def test_security_refusal_during_cleanup_remains_fatal(refusal_type, active_type):
    from types import SimpleNamespace
    refusal = refusal_type('SYNTHETIC SECURITY REFUSAL')
    closed = []

    def observer_close():
        closed.append('observer')
        raise refusal

    def route_close():
        closed.append('route')
        raise driver.PlaywrightError('SYNTHETIC ROUTE TEARDOWN')

    observer = SimpleNamespace(request_filter=object(), close=observer_close)
    route = SimpleNamespace(close=route_close)
    primary = active_type('SYNTHETIC PRIMARY') if active_type else None
    with pytest.raises(refusal_type) as raised:
        driver._close_detail_resources(observer, route, active_error=primary)
    assert raised.value is refusal
    assert observer.request_filter is None and closed == ['observer', 'route']

@pytest.mark.parametrize('fresh', [True, False])
def test_exact_history_predecessor_requires_fresh_owned_response(monkeypatch, fresh):
    class BackPage(SourcePage):
        def __init__(self):
            super().__init__()
            self.url = DETAIL_URL
            self.back_calls = 0

        def evaluate(self, script, expected):
            assert expected == LIST_URL and 'n.entries()' in script
            return True

        def go_back(self, **kwargs):
            self.back_calls += 1
            self.commit_navigation(LIST_URL)
            if fresh:
                self.emit_grid_response(response())

    page = BackPage()
    observer = driver.ListObserver(page)
    monkeypatch.setattr(driver, 'wait_idle', lambda *a, **kw: None)
    original = observer.wait
    monkeypatch.setattr(observer, 'wait', lambda after, timeout=45: original(after, timeout=0))
    history = {'enabled': True, 'detail_url': DETAIL_URL}
    try:
        restored = driver._restore_list_response(page, observer, LIST_URL, TAXPAYER, history=history)
        assert restored['sequence'] > restored['after_sequence']
        assert page.back_calls == 1
        assert len(page.navigated) == (1 if fresh else 2)
        assert history['enabled'] is fresh
    finally:
        observer.close()


def test_history_predecessor_mismatch_uses_regular_restore(monkeypatch):
    class WrongHistory(SourcePage):
        def evaluate(self, script, expected):
            return False

        def go_back(self, **kwargs):
            raise AssertionError('Wrong history predecessor must not navigate')

    page = WrongHistory()
    page.url = DETAIL_URL
    observer = driver.ListObserver(page)
    monkeypatch.setattr(driver, 'wait_idle', lambda *a, **kw: None)
    history = {'enabled': True, 'detail_url': DETAIL_URL}
    try:
        driver._restore_list_response(page, observer, LIST_URL, TAXPAYER, history=history)
        assert page.navigated == [LIST_URL]
        assert not history['enabled']
    finally:
        observer.close()

@pytest.mark.parametrize('start,target,expected_steps', [(2, 3, ['next']), (3, 2, ['prev']),
                                                       (2, 2, [])])
def test_restore_steps_directly_from_verified_offset(monkeypatch, start, target, expected_steps):
    steps = []
    class Observer:
        sequence = 1

        def _check_state(self):
            pass

        def wait(self, before):
            assert before == self.sequence
            self.sequence += 1
            offset = (start - 1 + steps.count('next') - steps.count('prev')) * 50
            return {'first': offset, 'page_size': 50}

    class Button:
        def __init__(self, direction):
            self.direction = direction

        def evaluate(self, expr):
            steps.append(self.direction)

        def dispose(self):
            pass

    page = SourcePage()
    observer = Observer()
    monkeypatch.setattr(driver, '_restore_list_response',
                        lambda *a, **kw: {'first': (start - 1) * 50, 'page_size': 50})
    monkeypatch.setattr(driver, '_list_paginator',
                        lambda _, selector: Button('next' if '-next' in selector else 'prev'))
    record = dict(run_fixture()['records'][0], list_page=target, list_page_size=50)
    result = driver._restore_inventory_page(page, observer, record, TAXPAYER, 10, None)
    assert result['first'] == (target - 1) * 50 and steps == expected_steps

@pytest.mark.parametrize('landing', ['detail', 'list', 'foreign', 'failed-response'])
def test_history_navigation_error_falls_back_only_from_owned_routes(monkeypatch, landing):
    class BrokenBack(SourcePage):
        def evaluate(self, script, expected):
            return True

        def go_back(self, **kwargs):
            if landing == 'foreign':
                self.commit_navigation('https://untrusted.invalid/foreign')
            elif landing in ('list', 'failed-response'):
                self.commit_navigation(LIST_URL)
                if landing == 'failed-response':
                    self.emit_grid_response(response(successful=False))
            raise driver.PlaywrightError('synthetic history navigation timeout')

    page = BrokenBack()
    page.url = DETAIL_URL
    observer = driver.ListObserver(page)
    monkeypatch.setattr(driver, 'wait_idle', lambda *a, **kw: None)
    history = {'enabled': True, 'detail_url': DETAIL_URL}
    try:
        if landing in ('foreign', 'failed-response'):
            with pytest.raises((RuntimeError, driver.PlaywrightError)):
                driver._restore_list_response(page, observer, LIST_URL, TAXPAYER, history=history)
            assert LIST_URL not in page.navigated or landing == 'failed-response' and page.navigated == [LIST_URL]
        else:
            restored = driver._restore_list_response(page, observer, LIST_URL, TAXPAYER, history=history)
            assert restored['sequence'] > restored['after_sequence']
            assert not history['enabled']
            assert page.navigated == ([LIST_URL] if landing == 'detail' else [LIST_URL, LIST_URL])
    finally:
        observer.close()


@pytest.mark.parametrize(('setting', 'expected_gotos', 'expected_backs'), [
    (None, 2, 0), ('01', 2, 0), ('1', 1, 1),
])
def test_collector_wires_only_literal_history_opt_in(
        tmp_path, monkeypatch, collector, setting, expected_gotos, expected_backs):
    if setting is None:
        monkeypatch.delenv('SPT_LIST_RESTORE_HISTORY', raising=False)
    else:
        monkeypatch.setenv('SPT_LIST_RESTORE_HISTORY', setting)

    class SameTabPage(SourcePage):
        gotos = 0
        backs = 0

        def goto(self, url, **kwargs):
            self.gotos += 1
            super().goto(url, **kwargs)

        def evaluate(self, script, expected):
            assert self.url == DETAIL_URL and expected == LIST_URL
            return True

        def go_back(self, **kwargs):
            self.backs += 1
            self.commit_navigation(LIST_URL)
            self.emit_grid_response(response())

        def set_viewport_size(self, size):
            pass

    def same_tab_view(page, *args, verify_source, **kwargs):
        verify_source()
        page.commit_navigation(DETAIL_URL)
        return page, False, DETAIL_URL

    monkeypatch.setattr(driver, 'open_return_readonly', same_tab_view)
    run = run_fixture()
    run['records'].append(deepcopy(run['records'][0]))
    page = SameTabPage()
    result = driver.collect_details(page, run, tmp_path)
    assert result['complete'] and collector == [DETAIL_URL, DETAIL_URL]
    assert (page.gotos, page.backs) == (expected_gotos, expected_backs)


@pytest.mark.parametrize('case', [
    'match', 'reordered', 'mismatch', 'duplicate', 'missing', 'short', 'ambiguous',
    'non-submitted', 'superseded',
])
def test_first_page_with_stale_previous_requires_exact_ordered_receipts(monkeypatch, case):
    from types import SimpleNamespace

    receipts = ['synthetic-a', 'synthetic-b']
    dom = list(receipts)
    if case == 'reordered':
        dom.reverse()
    elif case == 'mismatch':
        dom[1] = 'synthetic-c'
    elif case == 'duplicate':
        dom[1] = dom[0]
        receipts[1] = receipts[0]
    elif case == 'missing':
        dom[1] = None
    elif case == 'short':
        dom.pop()
    elif case == 'ambiguous':
        dom = None

    restored = {'first': 0, 'page_size': 50, 'total': 2, 'sequence': 1, 'rows': [
        {'RecordId': f'synthetic-record-{n}', 'BpsNo': receipt}
        for n, receipt in enumerate(receipts)
    ]}
    observer = SimpleNamespace(latest={**restored}, _check_state=lambda: None)

    def read_receipts(script, **kwargs):
        if case == 'superseded':
            observer.latest = {**restored, 'sequence': 2}
        return dom

    owner = SimpleNamespace(query_selector=lambda _: None, dispose=lambda: None,
                            evaluate=read_receipts)
    table = SimpleNamespace(first=SimpleNamespace(element_handle=lambda:
        SimpleNamespace(evaluate_handle=lambda _: owner)))
    page = SimpleNamespace(locator=lambda _: table)
    monkeypatch.setattr(driver, '_restore_list_response', lambda *a, **kw: restored)
    monkeypatch.setattr(driver, '_list_paginator', lambda *a: SimpleNamespace(dispose=lambda: None))
    record = dict(run_fixture()['records'][0], list_page=1, list_page_size=50,
                  source_status='SPT Draft' if case == 'non-submitted' else 'SPT Dilaporkan')
    if case == 'match':
        assert driver._restore_inventory_page(page, observer, record, TAXPAYER, 2, None) is restored
    else:
        with pytest.raises(RuntimeError, match='Enabled Previous contradicts verified first page'):
            driver._restore_inventory_page(page, observer, record, TAXPAYER, 2, None)
