"""Large-grid elapsed-budget scaling: synthetic Edge UI only, no live access.

The flat 180 s per-table budget truncated legitimately large L3 grids (live:
60+ server-bound pages at ~20 s each) as PARTIAL with
'Table capture elapsed budget exceeded'. Per-page browser cost is already one
fused owner-bound RPC and is dominated by the server grid fetch, so the host
budget now scales with verified progress and still stops at a hard ceiling.

Preparation (page-size selection, pilot guard, first-page navigation, Previous
inspection and rewind) is bounded by its own allowance. Live 2 Dec 2026 it
consumed 158.5 s of the 180 s initial budget, leaving 20.6 s for a page that
needed 68.6 s, so a table that captured 4,654 rows the day before truncated at
500. Readiness and pagination are now timed separately under one ceiling.
"""
import inspect
import time

import pytest

import coretax_browser as driver
from spt_desktop import diagnostics as d
from support_isolated_browser import browser as browser, context as context
from test_corporate_dom_page_size import fixture
from test_diagnostics import records


PAGES = 12
SIZE = 500
SERVER_MS = 400


def slow_pages(page, pages=PAGES):
    """Make every Next click behave like a server-bound grid fetch."""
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
    }''', SERVER_MS)


@pytest.fixture
def page(context):
    owned = context.new_page()
    owned.route('**/*', lambda route: route.abort())
    owned.set_default_timeout(5000)
    return owned


def test_large_multi_page_capture_is_not_truncated_by_the_flat_base_budget(
        page, monkeypatch, tmp_path):
    total = PAGES * SIZE
    table = fixture(page, total=total, selected=SIZE)
    slow_pages(page)
    # A base budget far below the total server-bound page time. Only verified
    # progress may extend it; the pre-fix flat budget stopped after ~2 pages.
    # The base is generous enough that the first page's DOM read fits even on a
    # slow CI runner -- the flake that was aborting shard-3 -- while still
    # being far below the total (12 x 400 ms = 4.8 s).
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 2.0)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_PAGE_BUDGET_SECONDS', 1.0)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 120)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'], captured.get('warning')
    assert captured['pages'] == PAGES
    assert captured['body_row_count'] == total
    assert page.evaluate('moves') == PAGES - 1
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert events == []


def test_large_capture_still_stops_at_the_hard_ceiling(page, monkeypatch, tmp_path):
    total = PAGES * SIZE
    table = fixture(page, total=total, selected=SIZE)
    slow_pages(page)
    # Progress may extend the budget, but never past the ceiling.
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_PAGE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 0.5)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert 1 <= captured['pages'] < PAGES
    # Only verified pages are retained; nothing is invented and the click that
    # was in flight at the ceiling is never retried.
    assert captured['body_row_count'] == captured['pages'] * SIZE
    assert page.evaluate('moves') <= captured['pages']
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] in (
        'before_next_click', 'state_poll', 'before_dom_read')
    assert events[0]['pages'] == captured['pages']


def test_stalled_page_mid_grid_still_fails_loudly_without_extra_click(
        page, monkeypatch, tmp_path):
    total = PAGES * SIZE
    table = fixture(page, total=total, selected=SIZE)
    slow_pages(page)
    # Page 3 of the grid never advances again.
    page.evaluate('''() => {
        const next=document.querySelector('.p-paginator-next');
        const slow=next.onclick;
        let clicks=0;
        next.onclick=()=>{if(++clicks>=3){moves++;return;} slow();};
    }''')
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 2)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_PAGE_BUDGET_SECONDS', 0.4)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 120)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert captured['pages'] == 3
    assert captured['body_row_count'] == 3 * SIZE
    assert page.evaluate('moves') == 3, 'A stalled page is never retried'
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'state_poll'


def test_default_page_allowance_has_headroom_over_measured_live_page_cost():
    """The rolling allowance must exceed a real slow page, not just a fast one.

    Live measurement on a 500-row L3 page (build 2037771): 34.0 s click +
    28.7 s DOM read = 62.7 s. The previous 60 s allowance cut that page off by
    2.7 s and aborted the whole table. Guard the constant against regressing
    back under the observed cost.
    """
    MEASURED_LIVE_PAGE_SECONDS = 62.7
    assert driver.TABLE_CAPTURE_PAGE_BUDGET_SECONDS >= MEASURED_LIVE_PAGE_SECONDS * 1.5, (
        'per-page allowance must keep headroom over the measured live page cost')
    assert driver.TABLE_CAPTURE_PAGE_BUDGET_SECONDS < driver.TABLE_CAPTURE_MAX_SECONDS


def test_slow_page_earns_twice_its_measured_duration(page, monkeypatch, tmp_path):
    """The allowance must track measured page cost, not a fixed constant.

    Live cost on the same 500-row grid swung from 62.7 s (build 2037771) to
    173.9 s (build cb37e3b), so a fixed per-page constant kept needing bumps.
    A page slower than the floor must earn 2x its own duration for the next.
    """
    total = PAGES * SIZE
    table = fixture(page, total=total, selected=SIZE)
    slow_pages(page)
    # Floor far below the real per-page cost: only the 2x-measured rule can
    # carry the capture past the second page. The base covers the first page
    # on a slow runner; SERVER_MS (400 ms) is below the 2x-measured allowance
    # that follows, so the rest of the grid is carried by progress alone.
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 2.0)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_PAGE_BUDGET_SECONDS', 0.02)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 120)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'], captured.get('warning')
    assert captured['pages'] == PAGES
    assert captured['body_row_count'] == total
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert events == [], 'adaptive allowance should have covered every page'


def test_overlay_readiness_timeout_has_headroom_over_the_measured_wait():
    """The loading-overlay wait must survive a slow server-bound grid.

    Live L3 table 3 held its overlay past the old hardcoded 45 s and aborted
    the whole panel as capture_timeout. The overlay is still the authoritative
    readiness signal, so the cap must sit well above the observed wait rather
    than being tuned for fast tables.
    """
    MEASURED_OVERLAY_WAIT_SECONDS = 60.7
    assert driver.TABLE_OVERLAY_TIMEOUT_MS >= MEASURED_OVERLAY_WAIT_SECONDS * 1000 * 1.5, (
        'overlay readiness timeout must keep headroom over the measured wait')


def test_cursor_path_overlay_budget_is_threaded_not_hardcoded():
    """The bundled large-table path must use the same overlay budget.

    wait_idle() only runs on the legacy path (cursor is None). The cursor path
    waits inside TABLE_VERIFIED_JS, whose idleDeadline used to be a hardcoded
    performance.now()+45000 -- so raising the Python constant alone left a
    60.7 s overlay still aborting at 45 s on the path the live run actually
    took. The JS must read the budget threaded from TABLE_OVERLAY_TIMEOUT_MS.
    """
    verified = driver.TABLE_VERIFIED_JS
    advance = driver.TABLE_CURSOR_ADVANCE_JS
    assert 'cursor.overlayMs' in verified, 'cursor path must read the threaded budget'
    assert 'performance.now()+45000' not in verified, 'cursor path still hardcodes 45 s'
    assert 'options.overlay_ms' in advance, 'advance must record the host overlay budget'
    # The fallback must be the host constant, not a second literal, and the
    # placeholder must actually have been substituted at import time.
    fallback = str(driver.TABLE_OVERLAY_TIMEOUT_MS)
    assert 'OVERLAY_MS_FALLBACK' not in verified, 'placeholder left unsubstituted'
    assert 'OVERLAY_MS_FALLBACK' not in advance, 'placeholder left unsubstituted'
    assert fallback in verified and fallback in advance, (
        'JS fallback must derive from TABLE_OVERLAY_TIMEOUT_MS')
    assert '45000' not in advance, 'advance still carries the retired 45 s cap'


def slow_preparation(monkeypatch, seconds):
    """Make table readiness cost wall time without touching pagination."""
    real = driver.maximize_page_size

    def slow(*args, **kwargs):
        time.sleep(seconds)
        return real(*args, **kwargs)

    monkeypatch.setattr(driver, 'maximize_page_size', slow)


def test_slow_preparation_does_not_consume_the_pagination_budget(
        page, monkeypatch, tmp_path):
    """Readiness cost must not starve pagination.

    Live 2 Dec 2026: preparation took 158.5 s of the 180 s initial budget and
    the table truncated at 500 of 4,654 rows. Preparation now has its own
    allowance, so a slow-but-healthy readiness path leaves pagination intact.
    """
    total = PAGES * SIZE
    table = fixture(page, total=total, selected=SIZE)
    slow_pages(page)
    slow_preparation(monkeypatch, 3.0)
    # Preparation (3 s) exceeds the pagination allowance (2 s). Before the fix
    # that alone exhausted the table budget; now it is charged separately.
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 2.0)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_PAGE_BUDGET_SECONDS', 1.0)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 120)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'], captured.get('warning')
    assert captured['pages'] == PAGES
    assert captured['body_row_count'] == total
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert events == [], 'preparation must not consume the pagination budget'


def test_expired_preparation_earns_no_pagination_allowance(page, monkeypatch, tmp_path):
    """A preparation that overruns its own allowance grants no page budget.

    The table must fail loudly as an empty PARTIAL rather than borrow time from
    a phase that never started, and no initial snapshot may be dispatched to
    retain a page it never earned.
    """
    total = PAGES * SIZE
    table = fixture(page, total=total, selected=SIZE)
    slow_pages(page)
    slow_preparation(monkeypatch, 1.0)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 0.3)
    # A generous pagination allowance must not rescue an expired preparation.
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_PAGE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 120)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert captured['pages'] == 0, 'no page was ever earned'
    assert captured['body_row_count'] == 0, 'no rows are invented'
    assert captured['rows'] == []
    assert page.evaluate('moves') == 0, 'no paginator click may be issued'
    rows = records(tmp_path / 'log')
    events = [r for r in rows if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1, 'the phase boundary is reported exactly once'
    assert events[0]['table_elapsed_stage'] == 'before_initial_snapshot'
    assert events[0]['pages'] == 0
    assert not [r for r in rows if r['event'] == 'table.page_timing'
                and r.get('table_page_stage') == 'initial'], (
        'an expired preparation must not dispatch the initial snapshot')


def test_preparation_allowance_is_bounded_by_the_absolute_ceiling():
    """Both phases share one ceiling; preparation cannot outlive it."""
    assert driver.TABLE_PRE_READ_BUDGET_SECONDS > 0
    assert driver.TABLE_PRE_READ_BUDGET_SECONDS <= driver.TABLE_CAPTURE_MAX_SECONDS
    # Preparation must be able to cover the measured live readiness cost
    # (158.5 s) without being an arbitrarily enlarged timeout.
    assert driver.TABLE_PRE_READ_BUDGET_SECONDS >= 158.5


def test_renderer_ceiling_maps_to_the_absolute_ceiling_not_a_fresh_constant():
    """A queued renderer command must not restart the 1,800 s ceiling.

    Passing the raw constant as ceiling_ms gave every cursor dispatch a fresh
    1,800 s window, so a command queued behind a slow page could outlive the
    host's own ceiling. The dispatched value must be the remaining time to the
    original absolute ceiling.
    """
    ceiling = driver.TABLE_CAPTURE_MAX_SECONDS
    # At table start the full ceiling is still available.
    assert driver._renderer_ceiling_ms(ceiling, 0.0) == ceiling * 1000
    # A cursor created late must receive only the remainder, never a fresh one.
    assert driver._renderer_ceiling_ms(ceiling, ceiling - 100) == 100_000
    assert driver._renderer_ceiling_ms(ceiling, ceiling - 1) == 1_000
    # Past the ceiling the renderer gets nothing, not a negative window.
    assert driver._renderer_ceiling_ms(ceiling, ceiling + 1) == 0.0
    # The dispatch must use that mapping rather than the raw constant.
    source = inspect.getsource(driver._capture_table)
    assert '_renderer_ceiling_ms(capture_ceiling, cursor_started)' in source
    assert 'TABLE_CAPTURE_MAX_SECONDS * 1000' not in source


def test_stop_is_authoritative_at_the_phase_boundary(page, monkeypatch, tmp_path):
    """Stop must be honoured between preparation and pagination.

    Cancellation is already checked during preparation, so raising on a fixed
    call count could fire there instead. Arm Stop only after preparation has
    recorded its final step, then assert no snapshot or cursor work follows.
    """
    total = PAGES * SIZE
    table = fixture(page, total=total, selected=SIZE)
    slow_pages(page)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 120)

    prepared = []
    real_reset = driver._record_large_table_reset

    def mark(step, *args, **kwargs):
        outcome = real_reset(step, *args, **kwargs)
        if step == 'total_pre_read':
            prepared.append(True)
        return outcome

    monkeypatch.setattr(driver, '_record_large_table_reset', mark)

    def check_cancel():
        if prepared:
            raise driver.CaptureCancelled()

    with d.session(tmp_path / 'log', 'worker') as log:
        with pytest.raises(driver.CaptureCancelled):
            driver.capture_table(page, table, 1, 1000, check_cancel=check_cancel,
                                 max_page_size=SIZE)
        assert log.flush()

    assert prepared, 'preparation must have completed before Stop was armed'
    rows = records(tmp_path / 'log')
    assert not [r for r in rows if r['event'] == 'table.page_timing'
                and r.get('table_page_stage') == 'initial'], (
        'Stop at the boundary must prevent the initial snapshot')
    assert page.evaluate('moves') == 0, 'no pagination work after Stop'


def test_pagination_expiry_still_stops_the_next_click_after_healthy_preparation(
        page, monkeypatch, tmp_path):
    """A pagination-phase expiry must still stop the next click.

    Preparation succeeds here, so the expiry belongs to the pagination phase
    and is classified before the next click rather than at the boundary.
    """
    from itertools import count
    from types import SimpleNamespace

    table = fixture(page, total=PAGES * SIZE, selected=100)
    slow_pages(page)
    # Preparation never expires; the pagination allowance does. The 100-row
    # path keeps the fake clock away from the host-CPU sampler, which reads
    # time.thread_time() on the 500-row path.
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    ticks = count(0, driver.TABLE_CAPTURE_BUDGET_SECONDS + 1)
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: next(ticks)))

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    assert captured['pages'] == 1
    assert page.evaluate('moves') == 0, 'an expired budget never clicks Next'
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_next_click'
    assert events[0]['pages'] == 1


def test_expired_preparation_stops_first_and_previous_navigation(page, monkeypatch, tmp_path):
    """Readiness must stop at its own action boundaries, not after the fact."""
    table = fixture(page, total=PAGES * SIZE, selected=SIZE)
    slow_pages(page)
    slow_preparation(monkeypatch, 1.0)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 0.3)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 120)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    steps = {r.get('table_reset_step') for r in records(tmp_path / 'log')
             if r['event'] == 'table.reset_timing'}
    assert 'first_lookup' not in steps, 'First lookup ran after preparation expiry'
    assert 'previous_lookup' not in steps, 'Previous lookup ran after preparation expiry'
    assert 'previous_limit_lookup' not in steps
    assert page.evaluate('moves') == 0, 'no navigation after preparation expiry'
    assert captured['complete'] is False and captured['pages'] == 0


def test_rewind_cannot_continue_after_preparation_expiry(page, monkeypatch, tmp_path):
    """Each rewind iteration is its own action boundary.

    A deterministic clock makes every navigation cost 100 s, so the allowance
    expires between the First click and the second Previous iteration.
    """
    from types import SimpleNamespace
    from test_pagination_actionability import fixture as action_fixture

    table = action_fixture(page, 1)  # at=1: First and Previous are actionable
    clock = {'now': 0.0}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))
    real_click = driver._click_table_paginator

    def click(*args, **kwargs):
        outcome = real_click(*args, **kwargs)
        clock['now'] += 100.0
        return outcome

    monkeypatch.setattr(driver, '_click_table_paginator', click)
    # The First click alone (100 s) exhausts the 50 s allowance, so the rewind
    # loop must refuse to navigate at its very first iteration.
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 50)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000)
        assert log.flush()

    assert page.evaluate('moves') == 1, 'the rewind must not issue a Previous click'
    assert captured['complete'] is False and captured['pages'] == 0
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_initial_snapshot'


def test_no_capture_rpc_is_dispatched_after_the_absolute_ceiling(page, monkeypatch, tmp_path):
    """An exhausted ceiling authorizes no further capture work."""
    table = fixture(page, total=PAGES * SIZE, selected=SIZE)
    slow_pages(page)
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 30)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 30)
    # Preparation alone outlives this ceiling.
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 0.001)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=SIZE)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['pages'] == 0 and captured['body_row_count'] == 0
    assert page.evaluate('moves') == 0
    rows = records(tmp_path / 'log')
    assert not [r for r in rows if r['event'] == 'table.page_timing'
                and r.get('table_page_stage') == 'initial'], (
        'no initial snapshot may be dispatched past the absolute ceiling')


def test_expired_initial_snapshot_cannot_certify_a_single_page_table(
        page, monkeypatch, tmp_path):
    """A single-page table must not be COMPLETE when its snapshot overran.

    Without a post-snapshot deadline check the loop exits on 'no Next control'
    before any budget test, so a late snapshot was certified COMPLETE.
    """
    from types import SimpleNamespace

    table = fixture(page, total=100, selected=100)  # one page, no Next control
    clock = {'now': 0.0}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))
    monkeypatch.setattr(driver, 'TABLE_PRE_READ_BUDGET_SECONDS', 10_000)
    # Zero pagination allowance: the snapshot can never fit inside it.
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_BUDGET_SECONDS', 0)
    monkeypatch.setattr(driver, 'TABLE_CAPTURE_MAX_SECONDS', 1800)

    with d.session(tmp_path / 'log', 'worker') as log:
        captured = driver.capture_table(page, table, 1, 1000, max_page_size=100)
        assert log.flush()

    assert captured['complete'] is False
    assert captured['warning'] == 'Table capture elapsed budget exceeded'
    events = [r for r in records(tmp_path / 'log') if r['event'] == 'table.elapsed_budget']
    assert len(events) == 1
    assert events[0]['table_elapsed_stage'] == 'before_next_click'
