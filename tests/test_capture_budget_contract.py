"""Overlay-wait timeout classification through the browser compatibility seam."""
import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

import coretax_browser as driver


class Clock:
    def __init__(self, now):
        self.now = now

    def monotonic(self):
        return self.now


def test_budget_limited_overlay_timeout_records_callback_and_expires(monkeypatch):
    monkeypatch.setattr(driver, 'time', Clock(0.0))
    timeouts = []

    def wait_idle(page, timeout_ms):
        timeouts.append(timeout_ms)
        raise PlaywrightTimeoutError('budget-limited overlay')

    monkeypatch.setattr(driver, 'wait_idle', wait_idle)
    observed = []
    with pytest.raises(driver._DeadlineExpired):
        driver._overlay_wait(object(), 0.001, None, on_timeout=observed.append)
    assert timeouts == [1]
    assert len(observed) == 1


def test_overlay_timeout_reraises_when_budget_remains(monkeypatch):
    monkeypatch.setattr(driver, 'time', Clock(0.0))

    def wait_idle(page, timeout_ms):
        raise PlaywrightTimeoutError('overlay still visible')

    monkeypatch.setattr(driver, 'wait_idle', wait_idle)
    with pytest.raises(PlaywrightTimeoutError, match='overlay still visible'):
        driver._overlay_wait(object(), 1000.0, None)
