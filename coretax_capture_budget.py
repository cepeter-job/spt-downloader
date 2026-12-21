"""Deadline and overlay-wait budget helpers for owned browser capture.

Narrow extraction from coretax_browser so the timing contract (deadline
authority, overlay budget rounding, preparation overrun classification) has one
owner independent of portal navigation and table capture. Existing
``coretax_browser`` names stay importable as re-exports; callers and tests keep
their current entry points, including monkeypatches of ``coretax_browser.time``.
The browser supplies its clock, wait and diagnostic-clock providers explicitly,
so this module has no reverse import of the browser.
"""
import time as _time

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from spt_desktop import diagnostics

# Readiness wait for the table loading overlay. Live L3 table 3 held its
# overlay past the old hardcoded 45 s and aborted the panel as capture_timeout;
# a slow server-bound grid is not a stall, so allow the same order of headroom
# as the page budget.
TABLE_OVERLAY_TIMEOUT_MS = 120000
# Default budget. Only table readiness opts into the longer one; every other
# caller (taxpayer search, detail panels, list observer) keeps the original
# 45 s so the unresponsive window is not widened without a measured need.
TABLE_OVERLAY_LEGACY_TIMEOUT_MS = 45000


def _clock(clock=None):
    return _time if clock is None else clock


def _check_cancel(check_cancel):
    if check_cancel:
        check_cancel()


class _DeadlineExpired(Exception):
    """Internal: a capture deadline expired before the next browser operation.

    Never escapes _capture_table. It exists so each phase can stop at its own
    action boundary instead of finishing and being judged afterwards. The
    caller decides the outcome: preparation yields an empty PARTIAL, pagination
    and finalization keep whatever was already verified.
    """


def _require_deadline(deadline, check_cancel, *, clock=None):
    """Stop and deadline authority before any further capture work.

    An already-dispatched synchronous browser RPC may finish late, but its
    completion must never authorize another capture, navigation or
    finalization operation. Resource disposal is exempt.
    """
    _check_cancel(check_cancel)
    if _clock(clock).monotonic() >= deadline:
        raise _DeadlineExpired()


def _remaining_ms(deadline, *, clock=None):
    """Time left before a deadline, floored at zero, in milliseconds."""
    return max(0.0, (deadline - _clock(clock).monotonic()) * 1000)


def _bounded_rpc(dispatch_deadline, accept_deadline, check_cancel, operation, *, clock=None):
    """Run one browser operation under the deadline contract.

    ``dispatch_deadline`` bounds whether the operation may start at all;
    ``accept_deadline`` bounds whether its result may still be used. They
    differ for polling: a short polling deadline stops repeated unsuccessful
    checks, while a slow but successful result is still valid within the
    capture allowance. No late result may authorize another capture
    operation, append page data, renew an expired deadline or certify
    COMPLETE.
    """
    _require_deadline(dispatch_deadline, check_cancel, clock=clock)
    outcome = operation()
    _require_deadline(accept_deadline, check_cancel, clock=clock)
    return outcome


def _overlay_wait(page, deadline, check_cancel, on_timeout=None, *, wait_idle, clock=None):
    """Wait for readiness under the deadline contract.

    Returns normally when the overlay clears. Raises _DeadlineExpired when the
    allowance, not the overlay, bounded the wait. Re-raises the original
    PlaywrightTimeoutError when the overlay itself did not clear while the
    allowance remained. Stop outranks both.

    The two expiry conditions are complementary: a wait dispatched with a
    clamped timeout is budget-limited even if it returns just before the
    absolute deadline, and an ordinary wait can still return after it.
    """
    timeout_ms, budget_limited = _overlay_wait_budget(deadline, clock=clock)
    try:
        wait_idle(page, timeout_ms=timeout_ms)
    except PlaywrightTimeoutError as exc:
        if on_timeout is not None:
            on_timeout(exc)
        _check_cancel(check_cancel)
        if budget_limited or _clock(clock).monotonic() >= deadline:
            raise _DeadlineExpired() from None
        raise


def _overlay_wait_budget(deadline, *, clock=None):
    """Overlay wait budget, and whether the allowance rather than the overlay bounds it.

    Playwright treats timeout=0 as "no timeout", so the remainder is rounded
    *up*: a 0.5 ms allowance becomes 1 ms rather than a disabled bound, and an
    exhausted allowance raises instead of waiting unbounded. The second value
    records whether the wait was budget-limited when dispatched, because
    rounding means the wait can time out just before the absolute deadline and
    the classification must not rely on the clock after the exception.
    """
    remaining = _remaining_ms(deadline, clock=clock)
    if remaining <= 0:
        raise _DeadlineExpired()
    timeout_ms = int(min(TABLE_OVERLAY_TIMEOUT_MS, -(-remaining // 1)))
    return timeout_ms, remaining < TABLE_OVERLAY_TIMEOUT_MS


def _renderer_ceiling_ms(capture_ceiling, cursor_started):
    """Remaining time to the absolute table ceiling, never a fresh constant.

    Passing TABLE_CAPTURE_MAX_SECONDS directly gave every cursor dispatch a
    fresh 1,800 s window, so a command queued behind a slow page could outlive
    the host's own ceiling.
    """
    return max(0.0, (capture_ceiling - cursor_started) * 1000)


def _preparation_overran(pre_read_deadline, check_cancel, *, clock=None):
    """Stop first, then report whether the preparation allowance is gone.

    Used where no enclosing block can catch _DeadlineExpired, so the caller
    returns an empty PARTIAL instead of raising.
    """
    _check_cancel(check_cancel)
    return _clock(clock).monotonic() >= pre_read_deadline


def _record_preparation_overrun(preparation_started, *, diagnostic_clock):
    """One fixed-category record for an exhausted preparation allowance."""
    diagnostics.record('table.elapsed_budget', level='WARNING',
                       table_elapsed_stage='before_initial_snapshot',
                       pages=0,
                       duration_ms=(diagnostic_clock() - preparation_started) * 1000)
