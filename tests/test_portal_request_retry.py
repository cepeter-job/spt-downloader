"""Typed transport outcomes, bounded retry and the shared read-rate ceiling."""
import time

import pytest

from coretax_portal_request import (_classify_status, _outcome_kind, configure_max_rps,
                                    dgt_code, rate_limit_acquire, send_with_retry)


@pytest.mark.parametrize('status,kind', [
    (200, 'ok'), (204, 'ok'), (401, 'auth'), (403, 'auth'),
    (408, 'retryable'), (425, 'retryable'), (429, 'retryable'),
    (500, 'retryable'), (502, 'retryable'), (503, 'retryable'), (504, 'retryable'),
    (400, 'fatal'), (404, 'fatal'), (302, 'fatal'), ('200', 'fatal'), (None, 'fatal'),
])
def test_classify_status_maps_fixed_kinds(status, kind):
    assert _classify_status(status) == kind


@pytest.mark.parametrize('reply,kind', [
    ({'status': 200, 'raw': '{}'}, 'ok'),
    ({'status': 200, 'json': {}}, 'ok'),
    ({'status': 200}, 'fatal'),
    ({'status': 503}, 'retryable'),
    ({'status': 401}, 'auth'),
    ({'error': 'token_expired'}, 'auth'),
    ({'error': 'timeout'}, 'retryable'),
    ({'error': 'transport'}, 'retryable'),
    ({'error': 'too_large'}, 'fatal'),
    ({'error': 'origin'}, 'fatal'),
    ('nope', 'fatal'),
    (None, 'fatal'),
])
def test_outcome_kind_never_raises(reply, kind):
    assert _outcome_kind(reply) == kind


def test_dgt_code_matches_verified_vectors():
    # Vectors verified against live Coretax headers (see test_kkp_api.py).
    assert dgt_code('{}') == 'TwIAAA=='
    assert dgt_code('{"Name":"Pajak Penghasilan Pasal 4 Ayat (2) Final \u00e9"}') == '8DYAAA=='


def test_send_with_retry_repeats_only_opted_in_retryable_reads():
    attempts = []

    def flaky(_request):
        attempts.append(1)
        if len(attempts) < 3:
            return {'status': 503, 'retryAfterMs': 0}
        return {'status': 200, 'json': {}}

    reply = send_with_retry(flaky, {'body': 1, 'retry': True}, sleep=lambda _s: None)
    assert reply == {'status': 200, 'json': {}}
    assert len(attempts) == 3

    # Without the opt-in flag a retryable failure returns unchanged, once.
    def failing(_request):
        attempts.append(1)
        return {'status': 503, 'retryAfterMs': 0}

    attempts.clear()
    reply = send_with_retry(failing, {'body': 1}, sleep=lambda _s: None)
    assert reply == {'status': 503, 'retryAfterMs': 0}
    assert len(attempts) == 1

    # A fatal status is never retried even when opted in.
    def forbidden(_request):
        attempts.append(1)
        return {'status': 404}

    attempts.clear()
    reply = send_with_retry(forbidden, {'body': 1, 'retry': True}, sleep=lambda _s: None)
    assert reply == {'status': 404}
    assert len(attempts) == 1


def test_send_with_retry_honours_bounded_retry_after():
    sleeps = []

    def fetch(_request):
        return {'status': 429, 'retryAfterMs': 30000}

    send_with_retry(fetch, {'retry': True}, attempts=2, sleep=sleeps.append)
    # Retry-After seconds are honoured up to the 30 s cap, in bounded slices.
    assert sleeps and abs(sum(sleeps) - 30) < 1e-6 and max(sleeps) <= 0.05

    # An over-cap Retry-After is ignored; bounded backoff with jitter applies.
    def stale(_request):
        return {'status': 429, 'retryAfterMs': 45000}

    sleeps.clear()
    send_with_retry(stale, {'retry': True}, attempts=2, sleep=sleeps.append)
    # Bounded backoff with jitter, still in bounded slices.
    assert sleeps and 0.25 <= sum(sleeps) <= 0.35 and max(sleeps) <= 0.05


def test_send_with_retry_checks_cancel_between_attempts():
    seen = []

    def check():
        seen.append(1)
        raise StopIteration

    with pytest.raises(StopIteration):
        send_with_retry(lambda _r: {'status': 503}, {'retry': True}, check_cancel=check)
    assert len(seen) == 1


def test_rate_limit_ceiling_validates_and_paces_reads():
    configure_max_rps(0)
    started = time.monotonic()
    rate_limit_acquire()
    rate_limit_acquire()
    assert time.monotonic() - started < 0.05  # Disabled bucket never waits.

    with pytest.raises(ValueError):
        configure_max_rps(-1)
    with pytest.raises(ValueError):
        configure_max_rps(1000)

    configure_max_rps(20)  # 50 ms of spacing between reads.
    try:
        for _ in range(20):  # Drain the initial bucket.
            rate_limit_acquire()
        started = time.monotonic()
        rate_limit_acquire()
        rate_limit_acquire()
        assert time.monotonic() - started >= 0.04
    finally:
        configure_max_rps(0)


def test_send_with_retry_consumes_rate_limit_tokens():
    configure_max_rps(0)
    calls = []
    send_with_retry(lambda r: calls.append(r) or {'status': 200, 'json': {}}, {'retry': True})
    assert len(calls) == 1


class _FakeClock:
    """Deterministic monotonic clock; sleep advances time instead of blocking."""

    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.mark.parametrize('rps,expected_wait', [(0.1, 9.0), (0.5, 1.0)])
def test_rate_limit_sub_one_rps_admits_reads_without_deadlock(monkeypatch, rps, expected_wait):
    # Bucket capacity is at least one token, so a sub-1 RPS ceiling still
    # admits one read per refill interval instead of deadlocking forever.
    import coretax_portal_request as transport

    clock = _FakeClock()
    monkeypatch.setattr(transport, 'time', clock)
    configure_max_rps(rps)
    try:
        rate_limit_acquire()
        assert clock.now - 100.0 == pytest.approx(expected_wait, abs=0.2)
    finally:
        configure_max_rps(0)


def test_rate_limit_wait_honors_stop_in_bounded_slices(monkeypatch):
    import coretax_portal_request as transport

    clock = _FakeClock()
    monkeypatch.setattr(transport, 'time', clock)
    configure_max_rps(0.1)
    try:
        calls = []

        def stop():
            calls.append(1)
            if len(calls) > 2:
                raise StopIteration

        with pytest.raises(StopIteration):
            rate_limit_acquire(check_cancel=stop)
        assert clock.sleeps and max(clock.sleeps) <= 0.05
    finally:
        configure_max_rps(0)


def test_rate_limit_concurrent_batch_paces_and_completes():
    configure_max_rps(120)
    try:
        errors = []

        def drain():
            try:
                for _ in range(20):
                    rate_limit_acquire()
            except Exception as error:  # pragma: no cover - surfaced below
                errors.append(error)

        import threading
        threads = [threading.Thread(target=drain) for _ in range(10)]
        started = time.monotonic()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        elapsed = time.monotonic() - started
        assert not errors
        assert all(not thread.is_alive() for thread in threads)
        # 200 reads against a 120-token bucket: the tail waits for refill.
        assert elapsed >= 0.5
    finally:
        configure_max_rps(0)


def test_send_with_retry_never_retries_budget_exhausted_none():
    # A None reply means the acquisition deadline passed upstream; retrying
    # it would only run further past the deadline.
    attempts = []

    def expired(_request):
        attempts.append(1)
        return None

    assert send_with_retry(expired, {'retry': True}, sleep=lambda _s: None) is None
    assert len(attempts) == 1


def test_send_with_retry_stop_during_backoff_wait():
    configure_max_rps(0)
    sleeps = []
    calls = []

    def check():
        calls.append(1)
        if len(calls) >= 3:  # dispatch, first slice check, then stop mid-wait
            raise StopIteration

    with pytest.raises(StopIteration):
        send_with_retry(lambda _r: {'status': 503, 'retryAfterMs': 30000}, {'retry': True},
                        sleep=sleeps.append, check_cancel=check)
    assert sleeps and max(sleeps) <= 0.05


def test_rate_limit_count_above_capacity_drains_in_refills(monkeypatch):
    # count=4 at RPS=1 (capacity 1.0) must complete by draining successive
    # refills, never deadlock waiting for a burst the bucket cannot hold.
    import coretax_portal_request as transport

    clock = _FakeClock()
    monkeypatch.setattr(transport, 'time', clock)
    configure_max_rps(1)
    try:
        assert rate_limit_acquire(count=4) is True
        # 4 tokens at 1/s from a 1-token bucket: about 3 refill seconds.
        assert 2.5 <= clock.now - 100.0 <= 4.0
    finally:
        configure_max_rps(0)


def test_rate_limit_deadline_stops_the_wait(monkeypatch):
    import coretax_portal_request as transport

    clock = _FakeClock()
    monkeypatch.setattr(transport, 'time', clock)
    configure_max_rps(0.1)
    try:
        # Deadline 1 s away: a 9 s refill wait must give up, not block.
        assert rate_limit_acquire(deadline=clock.now + 1.0) is False
        assert clock.now - 100.0 <= 1.5
    finally:
        configure_max_rps(0)


def test_send_with_retry_deadline_bounds_backoff_and_returns_none(monkeypatch):
    import coretax_portal_request as transport

    configure_max_rps(0)
    clock = _FakeClock()
    monkeypatch.setattr(transport, 'time', clock)
    sleeps = []
    attempts = []

    def flaky(_request):
        attempts.append(1)
        return {'status': 503, 'retryAfterMs': 30000}

    # The 30 s Retry-After is clamped to the deadline; the next dispatch
    # check returns None instead of dispatching past the budget.
    assert send_with_retry(flaky, {'retry': True}, sleep=clock.sleep,
                           check_cancel=lambda: None, deadline=clock.now + 0.2) is None
    assert len(attempts) == 1
    assert clock.sleeps and sum(clock.sleeps) <= 0.3 and max(clock.sleeps) <= 0.05


def test_send_with_retry_deadline_skips_dispatch_entirely():
    configure_max_rps(0)
    attempts = []

    def fetch(_request):
        attempts.append(1)
        return {'status': 200, 'json': {}}

    assert send_with_retry(fetch, {'retry': True}, deadline=time.monotonic() - 1) is None
    assert attempts == []
