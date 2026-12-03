"""Preparation and pagination deadline enforcement at browser RPC boundaries.

Synthetic Edge UI only; no live accounts, endpoints or captured values.

The 2 Dec 2026 live run truncated L3-B at 500 of 4,654 rows because readiness
was charged against the pagination budget. Separating the allowances is not
enough on its own: a deadline must stop the next browser operation, not merely
classify the result after that operation has already run.
"""
from contextlib import contextmanager
from types import SimpleNamespace

from playwright.sync_api import ElementHandle

import pytest

import coretax_browser as driver
from spt_desktop import diagnostics as d
from support_isolated_browser import browser as browser, context as context
from test_corporate_dom_page_size import fixture
from test_diagnostics import records


PAGES = 12
SIZE = 500


def slow_pages(page, pages=PAGES):
    page.evaluate('''ms => {
        const next=document.querySelector('.p-paginator-next');
        const draw=window.draw;
        next.onclick=()=>{
            moves++;
            const overlay=document.createElement('div');
            overlay.className='p-datatable-loading-overlay';
            overlay.style.cssText='position:absolute;inset:0;width:40px;height:40px';
            document.querySelector('.p-datatable').append(overlay);
            setTimeout(()=>{at++;draw();overlay.remove();}, ms);
        };
    }''', 400)


@pytest.fixture
def page(context):
    owned = context.new_page()
    owned.route('**/*', lambda route: route.abort())
    owned.set_default_timeout(5000)
    return owned


class ClockProxy:
    """Forward to a real locator while charging wall time to chosen calls."""

    def __init__(self, target, clock, delay, *, on_evaluate=False, on_handle=False):
        self._target = target
        self._clock = clock
        self._delay = delay
        self._on_evaluate = on_evaluate
        self._on_handle = on_handle

    def __getattr__(self, name):
        return getattr(self._target, name)

    def element_handle(self):
        handle = self._target.element_handle()
        if self._on_handle:
            self._clock['now'] += self._delay
        return handle

    def evaluate(self, expression, arg=None):
        outcome = (self._target.evaluate(expression) if arg is None
                   else self._target.evaluate(expression, arg))
        if self._on_evaluate:
            self._clock['now'] += self._delay
        return outcome


def frozen_clock(monkeypatch, *, thread_time=False):
    clock = {'now': 0.0}
    fields = {'monotonic': lambda: clock['now']}
    if thread_time:
        fields['thread_time'] = lambda: 0.0
    monkeypatch.setattr(driver, 'time', SimpleNamespace(**fields))
    return clock


def test_expired_owner_acquisition_stops_preparation(page, monkeypatch, tmp_path):
    """Owner acquisition is browser work and must respect the allowance."""
    table = fixture(page, total=PAGES * SIZE, selected=SIZE)
    clock = frozen_clock(monkeypatch)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)
    # element_handle() alone returns after the allowance is gone.
    late = ClockProxy(table, clock, 181.0, on_handle=True)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, late, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'] is False and captured['pages'] == 0
    steps = {r.get('table_reset_step') for r in records(tmp_path / 'log')
             if r['event'] == 'table.reset_timing'}
    assert 'size_action' not in steps, 'page-size selection ran after expiry'
    assert 'pilot_guard' not in steps
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_initial_snapshot'


def test_expired_first_lookup_prevents_the_click(page, monkeypatch, tmp_path):
    """The allowance is rechecked between the First lookup and its click."""
    table = fixture(page, total=PAGES * SIZE, selected=SIZE)
    slow_pages(page)
    # Start on page 2 so the First control is actionable; at page 1 it is
    # disabled and the click guard would never be exercised.
    page.evaluate('() => { at = 1; draw(); }')
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    real_reset = driver._record_large_table_reset

    def mark(step, *args, **kwargs):
        outcome = real_reset(step, *args, **kwargs)
        if step == 'first_lookup':
            clock['now'] = 181.0  # the lookup consumed the whole allowance
        return outcome

    monkeypatch.setattr(driver, '_record_large_table_reset', mark)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert page.evaluate('moves') == 0, 'First must not be clicked after expiry'
    assert captured['complete'] is False and captured['pages'] == 0


def test_expired_previous_lookup_prevents_the_click(page, monkeypatch, tmp_path):
    """The allowance is rechecked between the Previous lookup and its click."""
    from test_pagination_actionability import fixture as action_fixture

    table = action_fixture(page, 1)
    clock = frozen_clock(monkeypatch)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    # The Previous lookup is timed through _timed_rewind_operation, which runs
    # even when per-stage aggregation is off for small page sizes.
    real_rewind = driver._timed_rewind_operation

    @contextmanager
    def rewind(timings, stage):
        with real_rewind(timings, stage):
            yield
        if stage == 'previous_lookup':
            clock['now'] = 181.0  # the lookup consumed the whole allowance

    monkeypatch.setattr(driver, '_timed_rewind_operation', rewind)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000)
        assert log.flush()

    # This fixture has no First control, so any click here would be Previous.
    assert page.evaluate('moves') == 0, 'Previous must not be clicked after expiry'
    assert captured['complete'] is False and captured['pages'] == 0


def test_expired_initial_snapshot_cannot_certify_a_single_page_table(
        page, monkeypatch, tmp_path):
    """A single-page table must not be COMPLETE when its snapshot overran.

    Without a post-snapshot deadline check the loop exits on 'no Next control'
    before any budget test, so a late snapshot was certified COMPLETE. The
    allowance here is positive; only the snapshot itself is late.
    """
    table = fixture(page, total=100, selected=100)  # one page, no Next control
    clock = frozen_clock(monkeypatch)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)
    # The snapshot alone costs 300 s, well past the 180 s pagination allowance.
    late = ClockProxy(table, clock, 300.0, on_evaluate=True)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, late, 1, 1000, max_page_size=100)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_next_click'


def test_failed_snapshot_skips_cursor_initialization(page, monkeypatch, tmp_path):
    """A snapshot that failed its deadline must not create a cursor."""
    table = fixture(page, total=PAGES * SIZE, selected=SIZE)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)
    late = ClockProxy(table, clock, 300.0, on_evaluate=True)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, late, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'] is False
    stages = {r.get('table_existing_rpc_stage') for r in records(tmp_path / 'log')
              if r['event'] == 'table.existing_rpc_timing'}
    assert 'cursor_init' not in stages, 'cursor was created after the snapshot failed'


def test_late_source_total_verification_cannot_certify_complete(
        page, monkeypatch, tmp_path):
    """A finalization read that overruns must not certify COMPLETE.

    The guard before the paginator lookup is not enough: the text read itself
    can cross the deadline and the table would still be returned COMPLETE.
    """
    table = fixture(page, total=100, selected=100)  # one page, would be COMPLETE
    clock = frozen_clock(monkeypatch)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    prepared = []
    real_reset = driver._record_large_table_reset

    def mark(step, *args, **kwargs):
        outcome = real_reset(step, *args, **kwargs)
        if step == 'total_pre_read':
            prepared.append(True)
        return outcome

    monkeypatch.setattr(driver, '_record_large_table_reset', mark)

    real_search = driver.re.search
    fired = []

    def slow_search(*args, **kwargs):
        outcome = real_search(*args, **kwargs)
        if prepared and not fired:
            fired.append(True)
            clock['now'] = 181.0  # the source-total text read overran
        return outcome

    monkeypatch.setattr(driver.re, 'search', slow_search)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert fired, 'the finalization read was never reached'
    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'finalization'


def test_late_first_click_prevents_the_overlay_wait(page, monkeypatch, tmp_path):
    """The First click must not authorize an overlay wait after expiry."""
    table = fixture(page, total=PAGES * SIZE, selected=SIZE)
    slow_pages(page)
    page.evaluate('() => { at = 1; draw(); }')  # First is actionable
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    real_click = driver._click_table_paginator

    def click(*args, **kwargs):
        outcome = real_click(*args, **kwargs)
        clock['now'] = 181.0  # the click itself consumed the allowance
        return outcome

    monkeypatch.setattr(driver, '_click_table_paginator', click)

    waits = []
    real_wait = driver.wait_idle

    def spy(target, timeout_ms=0):
        waits.append(timeout_ms)
        return real_wait(target, timeout_ms=timeout_ms)

    monkeypatch.setattr(driver, 'wait_idle', spy)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert page.evaluate('moves') == 1, 'the First click itself was allowed'
    assert waits == [], 'overlay wait dispatched after preparation expiry'
    assert captured['complete'] is False and captured['pages'] == 0


def test_late_cursor_creation_prevents_the_cursor_dispatch(page, monkeypatch, tmp_path):
    """Cursor creation is a browser RPC and must not authorize a dispatch."""
    table = fixture(page, total=PAGES * SIZE, selected=SIZE)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    real_rpc = driver._timed_existing_rpc

    @contextmanager
    def rpc(stage, *args, **kwargs):
        with real_rpc(stage, *args, **kwargs) as timing:
            yield timing
        if stage == 'cursor_init':
            clock['now'] = 181.0  # creation overran the pagination allowance

    monkeypatch.setattr(driver, '_timed_existing_rpc', rpc)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'] is False
    stages = {r.get('table_existing_rpc_stage') for r in records(tmp_path / 'log')
              if r['event'] == 'table.existing_rpc_timing'}
    assert 'cursor_init' in stages, 'the cursor was created'
    assert 'cursor_turn' not in stages, 'cursor dispatched after creation overran'
    assert page.evaluate('moves') == 0


def test_overlay_wait_budget_is_never_zero(monkeypatch):
    """Playwright treats timeout=0 as 'no timeout', so it must never be zero."""
    clock = frozen_clock(monkeypatch)
    clock['now'] = 0.0
    # A sub-millisecond remainder rounds up to 1 ms, never to a disabled bound.
    assert driver._overlay_wait_budget(0.0005) == (1, True)
    with pytest.raises(driver._DeadlineExpired):
        driver._overlay_wait_budget(0.0)
    # A full allowance uses the overlay timeout and is not budget-limited.
    timeout_ms, budget_limited = driver._overlay_wait_budget(1000.0)
    assert timeout_ms == driver.TABLE_OVERLAY_TIMEOUT_MS
    assert budget_limited is False
    # A short remainder is clamped and flagged as budget-limited.
    timeout_ms, budget_limited = driver._overlay_wait_budget(10.0)
    assert timeout_ms == 10_000
    assert budget_limited is True


def test_negative_source_total_lookup_after_deadline_is_partial(
        page, monkeypatch, tmp_path):
    """A lookup that finds nothing must still be checked against the deadline."""
    table = fixture(page, total=100, selected=100)
    # No paginator-current element: the lookup returns None.
    page.evaluate("() => document.querySelector('.p-paginator-current').remove()")
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    prepared = []
    real_reset = driver._record_large_table_reset

    def mark(step, *args, **kwargs):
        outcome = real_reset(step, *args, **kwargs)
        if step == 'total_pre_read':
            prepared.append(True)
        return outcome

    monkeypatch.setattr(driver, '_record_large_table_reset', mark)

    real_qs = ElementHandle.query_selector

    def slow_qs(handle, selector):
        outcome = real_qs(handle, selector)
        if prepared and selector == '.p-paginator-current':
            clock['now'] = 181.0  # the lookup overran and found nothing
        return outcome

    monkeypatch.setattr(ElementHandle, 'query_selector', slow_qs)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert prepared, 'finalization was never reached'
    assert captured['complete'] is False, 'a negative lookup must not certify'
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert 'source_total' not in captured
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'finalization'


def test_legacy_state_lookup_after_deadline_prevents_the_next_click(
        page, monkeypatch, tmp_path):
    """The non-cursor path gets the same contract as preparation."""
    table = fixture(page, total=PAGES * SIZE, selected=100)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    prepared = []
    real_reset = driver._record_large_table_reset

    def mark(step, *args, **kwargs):
        outcome = real_reset(step, *args, **kwargs)
        if step == 'total_pre_read':
            prepared.append(True)
            clock['now'] = 100.0  # leaves 80 s of the 180 s allowance
        return outcome

    monkeypatch.setattr(driver, '_record_large_table_reset', mark)

    real_evaluate = ElementHandle.evaluate

    def slow_state(handle, expression, arg=None):
        outcome = real_evaluate(handle, expression, arg)
        if prepared and expression == driver.STATE_JS:
            clock['now'] = 300.0  # the state read overran the allowance
        return outcome

    monkeypatch.setattr(ElementHandle, 'evaluate', slow_state)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert prepared, 'the legacy pagination path was never reached'
    assert page.evaluate('moves') == 0, 'Next must not be clicked after expiry'
    assert captured['complete'] is False
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_next_click'


def test_late_legacy_snapshot_cannot_renew_or_certify(page, monkeypatch, tmp_path):
    """A late snapshot on the legacy path must not append rows or renew.

    The post-snapshot check used to be cursor-only, so a legacy snapshot that
    finished after the deadline was accepted, renewed the allowance and could
    still be certified COMPLETE.
    """
    table = fixture(page, total=PAGES * SIZE, selected=100)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    real_click = driver._click_table_paginator
    real_evaluate = ElementHandle.evaluate
    state = {'clicked': False}

    def click(*args, **kwargs):
        outcome = real_click(*args, **kwargs)
        clock['now'] = 179.0  # just inside the allowance
        state['clicked'] = True
        return outcome

    def slow_snapshot(handle, expression, arg=None):
        outcome = real_evaluate(handle, expression, arg)
        if state['clicked'] and expression == driver.TABLE_VERIFIED_JS:
            clock['now'] = 181.0  # the snapshot finished after the deadline
        return outcome

    monkeypatch.setattr(driver, '_click_table_paginator', click)
    monkeypatch.setattr(ElementHandle, 'evaluate', slow_snapshot)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert state['clicked'], 'the first Next click was allowed'
    assert captured['complete'] is False, 'a late snapshot must not certify'
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert captured['pages'] == 1, 'the late page was not appended'
    assert captured['body_row_count'] == 100, 'no late rows were accepted'
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_dom_read'


def test_second_next_lookup_after_deadline_prevents_the_click(
        page, monkeypatch, tmp_path):
    """The Next lookup must not authorize the click that follows it."""
    table = fixture(page, total=PAGES * SIZE, selected=100)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    real_qs = ElementHandle.query_selector
    lookups = []

    def counting_qs(handle, selector):
        outcome = real_qs(handle, selector)
        if selector.startswith('.p-paginator-next'):
            lookups.append(selector)
            if len(lookups) >= 2:
                clock['now'] = 181.0  # the second lookup overran
        return outcome

    monkeypatch.setattr(ElementHandle, 'query_selector', counting_qs)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert len(lookups) >= 2, 'the second Next lookup was reached'
    assert page.evaluate('moves') == 0, 'Next must not be clicked after expiry'
    assert captured['complete'] is False


def test_late_page_size_label_read_prevents_the_option_click(
        page, monkeypatch, tmp_path):
    """The page-size option must not be clicked after the label read overruns."""
    table = fixture(page, total=PAGES * SIZE, selected=100)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    prepared = []
    real_reset = driver._record_large_table_reset

    def mark(step, *args, **kwargs):
        outcome = real_reset(step, *args, **kwargs)
        if step == 'total_pre_read':
            prepared.append(True)
        return outcome

    monkeypatch.setattr(driver, '_record_large_table_reset', mark)

    real_inner = ElementHandle.inner_text
    fired = []

    def slow_label(handle):
        outcome = real_inner(handle)
        # The first digit-only inner_text is the selected page-size label;
        # page-size selection runs before total_pre_read is recorded.
        if not fired and outcome.strip().isdigit():
            fired.append(True)
            clock['now'] = 181.0  # the label read overran the allowance
        return outcome

    monkeypatch.setattr(ElementHandle, 'inner_text', slow_label)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert fired, 'the page-size label was read'
    assert page.evaluate('sizeChanges') == [], 'no page-size option was clicked'
    assert captured['complete'] is False and captured['pages'] == 0


def test_expired_legacy_pagination_does_not_dispatch_a_poll(
        page, monkeypatch, tmp_path):
    """The poll RPC must not be dispatched after the deadline has passed."""
    table = fixture(page, total=PAGES * SIZE, selected=100)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    real_click = driver._click_table_paginator
    real_evaluate = ElementHandle.evaluate
    state = {'clicked': False, 'polls': 0}

    def click(*args, **kwargs):
        outcome = real_click(*args, **kwargs)
        clock['now'] = 181.0  # the click consumed the allowance
        state['clicked'] = True
        return outcome

    def count_polls(handle, expression, arg=None):
        if state['clicked'] and expression == driver.STATE_JS:
            state['polls'] += 1
        return real_evaluate(handle, expression, arg)

    monkeypatch.setattr(driver, '_click_table_paginator', click)
    monkeypatch.setattr(ElementHandle, 'evaluate', count_polls)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert state['clicked'], 'the Next click was allowed'
    assert state['polls'] == 0, 'a state poll was dispatched after expiry'
    assert captured['complete'] is False
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'state_poll'


def test_expired_cursor_pagination_does_not_dispatch_a_poll(
        page, monkeypatch, tmp_path):
    """The cursor poll RPC must not be dispatched after the deadline."""
    table = fixture(page, total=PAGES * SIZE, selected=SIZE)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    real_rpc = driver._timed_existing_rpc

    @contextmanager
    def rpc(stage, *args, **kwargs):
        with real_rpc(stage, *args, **kwargs) as timing:
            yield timing
        if stage == 'cursor_turn':
            clock['now'] = 181.0  # the advance consumed the allowance

    monkeypatch.setattr(driver, '_timed_existing_rpc', rpc)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    stages = [r.get('table_existing_rpc_stage') for r in records(tmp_path / 'log')
              if r['event'] == 'table.existing_rpc_timing']
    assert 'cursor_turn' in stages, 'the cursor advance was dispatched'
    assert 'cursor_poll' not in stages, 'a cursor poll was dispatched after expiry'
    assert captured['complete'] is False


def test_budget_limited_overlay_timeout_retains_partial(page, monkeypatch, tmp_path):
    """A clamped overlay wait that times out is a PARTIAL, not a failure."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    table = fixture(page, total=PAGES * SIZE, selected=100)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    def budget_timeout(target, timeout_ms=0):
        clock['now'] = 181.0  # the clamped wait ran out with the allowance
        raise PlaywrightTimeout('overlay wait exceeded the remaining allowance')

    real_click = driver._click_table_paginator

    def click(*args, **kwargs):
        outcome = real_click(*args, **kwargs)
        # Leave only half a second of the allowance, so the overlay wait is
        # dispatched budget-limited and its timeout is an expiry.
        clock['now'] = 179.5
        return outcome

    monkeypatch.setattr(driver, '_click_table_paginator', click)
    monkeypatch.setattr(driver, 'wait_idle', budget_timeout)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert captured['pages'] == 1, 'the verified page was retained'
    assert captured['body_row_count'] == 100
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_dom_read'


def test_slow_successful_poll_is_accepted_within_the_capture_allowance(
        page, monkeypatch, tmp_path):
    """A poll slower than the 30 s polling deadline is still valid if it succeeded.

    The polling deadline bounds repeated unsuccessful waits; it must not reject
    a wait that proved the page advanced while the capture allowance still has
    time left.
    """
    table = fixture(page, total=200, selected=100)  # two pages
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    real_click = driver._click_table_paginator
    real_wait = driver._wait_for_advance
    state = {'clicked': False, 'waited': False}

    def click(*args, **kwargs):
        outcome = real_click(*args, **kwargs)
        if not state['clicked']:
            clock['now'] = 5.0  # the polling deadline becomes 35 s
            state['clicked'] = True
        return outcome

    def slow_wait(*args, **kwargs):
        outcome = real_wait(*args, **kwargs)
        if state['clicked'] and not state['waited']:
            state['waited'] = True
            clock['now'] = 40.0  # past the polling deadline, inside capture
        return outcome

    monkeypatch.setattr(driver, '_click_table_paginator', click)
    monkeypatch.setattr(driver, '_wait_for_advance', slow_wait)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert state['waited'], 'the slow wait was reached'
    assert captured['pages'] == 2, 'a slow but successful poll was rejected'
    assert captured['complete'] is True, captured.get('warning')


def test_pagination_poll_waits_in_the_renderer_not_per_iteration(
        page, monkeypatch, tmp_path):
    """One wait per page advance, not one round trip every 120 ms."""
    table = fixture(page, total=300, selected=100)  # three pages
    slow_pages(page)
    slices = []
    real_wait = driver._wait_for_advance

    def record(target, cursor, container, state, timeout_ms):
        slices.append(timeout_ms)
        return real_wait(target, cursor, container, state, timeout_ms)

    monkeypatch.setattr(driver, '_wait_for_advance', record)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert captured['pages'] == 3
    # One wait per advance, and never more than the slice constant.
    assert len(slices) == captured['pages'] - 1, f'{len(slices)} waits'
    assert all(0 < ms <= driver.TABLE_POLL_SLICE_MS for ms in slices), slices


def test_stop_outranks_a_budget_limited_overlay_timeout(page, monkeypatch, tmp_path):
    """Stop must win over ordinary timeout classification."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    table = fixture(page, total=PAGES * SIZE, selected=100)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    armed = []
    real_click = driver._click_table_paginator

    def click(*args, **kwargs):
        return real_click(*args, **kwargs)

    def budget_timeout(target, timeout_ms=0):
        # Arm Stop exactly when the budget-limited wait expires, so only the
        # timeout handler can observe it.
        armed.append(True)
        clock['now'] = 181.0
        raise PlaywrightTimeout('overlay wait exceeded the remaining allowance')

    def stop():
        if armed:
            raise driver.CaptureCancelled('synthetic stop')

    monkeypatch.setattr(driver, '_click_table_paginator', click)
    monkeypatch.setattr(driver, 'wait_idle', budget_timeout)

    with pytest.raises(driver.CaptureCancelled):
        driver.capture_table(page, table, 1, 1000, check_cancel=stop,
                             max_page_size=100)

    assert armed, 'Stop was armed at the budget-limited wait'


def test_ordinary_overlay_timeout_after_the_deadline_retains_partial(
        page, monkeypatch, tmp_path):
    """An unclamped wait can still return after the capture deadline.

    The budget-limited flag alone is not enough: a full 120 s wait dispatched
    with 121 s left can return at 122 s, past the deadline, and must be
    classified as expiry rather than escaping.
    """
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    table = fixture(page, total=PAGES * SIZE, selected=100)
    slow_pages(page)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    def late_timeout(target, timeout_ms=0):
        # Dispatched with the full overlay budget, but returns past the
        # capture deadline.
        clock['now'] = 181.0
        raise PlaywrightTimeout('overlay cleared too late')

    monkeypatch.setattr(driver, 'wait_idle', late_timeout)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert captured['pages'] == 1, 'the verified page was retained'
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_dom_read'


def test_page_size_selection_timeout_is_classified_as_preparation_expiry(
        page, monkeypatch, tmp_path):
    """Page-size selection uses the same timeout contract as the other waits."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    table = fixture(page, total=PAGES * SIZE, selected=100)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    def late_timeout(target, timeout_ms=0):
        clock['now'] = 181.0  # the readiness wait outlasted the allowance
        raise PlaywrightTimeout('page-size overlay cleared too late')

    monkeypatch.setattr(driver, 'wait_idle', late_timeout)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert captured['pages'] == 0, 'preparation expiry yields an empty PARTIAL'
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_initial_snapshot'


def test_stop_during_page_size_label_read_prevents_the_option_click(
        page, monkeypatch, tmp_path):
    """Stop must be honoured before the page-size option click."""
    table = fixture(page, total=PAGES * SIZE, selected=100)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    armed = []
    real_inner = ElementHandle.inner_text

    def arm_on_label(handle):
        outcome = real_inner(handle)
        if outcome.strip().isdigit():
            armed.append(True)  # Stop arrives while the label is read
        return outcome

    monkeypatch.setattr(ElementHandle, 'inner_text', arm_on_label)

    def stop():
        if armed:
            raise driver.CaptureCancelled('synthetic stop')

    with pytest.raises(driver.CaptureCancelled):
        driver.capture_table(page, table, 1, 1000, check_cancel=stop,
                             max_page_size=SIZE)

    assert armed, 'Stop was armed during the label read'
    assert page.evaluate('sizeChanges') == [], 'no option clicked after Stop'


def test_stop_during_page_size_overlay_timeout_raises_cancelled(
        page, monkeypatch, tmp_path):
    """Stop must outrank a budget-limited page-size overlay timeout."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    table = fixture(page, total=PAGES * SIZE, selected=100)
    clock = frozen_clock(monkeypatch, thread_time=True)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 180)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    armed = []

    def budget_timeout(target, timeout_ms=0):
        armed.append(True)  # Stop arrives as the wait expires
        clock['now'] = 181.0
        raise PlaywrightTimeout('page-size overlay cleared too late')

    monkeypatch.setattr(driver, 'wait_idle', budget_timeout)

    def stop():
        if armed:
            raise driver.CaptureCancelled('synthetic stop')

    with pytest.raises(driver.CaptureCancelled):
        driver.capture_table(page, table, 1, 1000, check_cancel=stop,
                             max_page_size=SIZE)

    assert armed, 'Stop was armed at the page-size overlay wait'


class _FakePage:
    """Minimal page stand-in that records wait durations."""

    def __init__(self):
        self.waits = []

    def wait_for_timeout(self, ms):
        self.waits.append(ms)


def test_pacing_separates_page_turns(monkeypatch):
    """A jittered sub-second pause keeps the access pattern from being bursty."""
    monkeypatch.setattr(driver, 'TABLE_PAGE_PACING_SECONDS', 0.35)
    monkeypatch.setattr(driver, 'TABLE_PAGE_PACING_JITTER_SECONDS', 0.25)
    monkeypatch.setattr(driver.random, 'uniform', lambda a, b: b)  # max jitter
    fake = _FakePage()

    driver._pace_between_pages(fake, None, None)

    assert fake.waits == [600.0]


def test_pacing_is_skipped_once_the_deadline_has_passed(monkeypatch):
    """Pacing must never extend a capture past its allowance."""
    clock = frozen_clock(monkeypatch)
    clock['now'] = 200.0
    monkeypatch.setattr(driver, 'TABLE_PAGE_PACING_SECONDS', 0.35)
    fake = _FakePage()

    driver._pace_between_pages(fake, 180.0, None)

    assert fake.waits == []


def test_pacing_is_clamped_to_the_remaining_allowance(monkeypatch):
    """A pause that would overrun the deadline is shortened, not skipped."""
    clock = frozen_clock(monkeypatch)
    clock['now'] = 179.9
    monkeypatch.setattr(driver, 'TABLE_PAGE_PACING_SECONDS', 0.35)
    monkeypatch.setattr(driver, 'TABLE_PAGE_PACING_JITTER_SECONDS', 0.25)
    monkeypatch.setattr(driver.random, 'uniform', lambda a, b: b)
    fake = _FakePage()

    driver._pace_between_pages(fake, 180.0, None)

    assert len(fake.waits) == 1
    assert abs(fake.waits[0] - 100.0) < 0.001  # the 0.1 s that remained


def test_stop_during_pacing_raises_cancelled(monkeypatch):
    """Stop wins before and after the pause."""
    monkeypatch.setattr(driver, 'TABLE_PAGE_PACING_SECONDS', 0.35)
    fake = _FakePage()

    def stop():
        raise driver.CaptureCancelled('synthetic stop')

    with pytest.raises(driver.CaptureCancelled):
        driver._pace_between_pages(fake, None, stop)

    assert fake.waits == [], 'Stop is checked before the wait'


def test_capture_paces_between_verified_pages(page, monkeypatch, tmp_path):
    """The pagination loop actually invokes pacing between pages."""
    table = fixture(page, total=200, selected=100)  # two pages
    calls = []
    real = driver._pace_between_pages

    def record(target, deadline, check_cancel):
        calls.append(deadline)
        return real(target, deadline, check_cancel)

    monkeypatch.setattr(driver, '_pace_between_pages', record)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert captured['pages'] == 2
    assert len(calls) == 1, 'pacing runs once between the two pages'
