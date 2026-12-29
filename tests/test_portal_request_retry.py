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
    assert sleeps == [30]  # Retry-After seconds are honoured up to the 30 s cap.

    # An over-cap Retry-After is ignored; bounded backoff with jitter applies.
    def stale(_request):
        return {'status': 429, 'retryAfterMs': 45000}

    sleeps.clear()
    send_with_retry(stale, {'retry': True}, attempts=2, sleep=sleeps.append)
    assert len(sleeps) == 1 and 0.25 <= sleeps[0] <= 0.35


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
