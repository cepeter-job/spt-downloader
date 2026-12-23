"""Shared test isolation.

The build-pin overlay lives under ``%LOCALAPPDATA%`` so a redeploy can
self-heal without a release. Tests must never touch the real profile: a
stray overlay there changes ``load_build_pins()``, and several modules read
it at *import* time into module-level constants (``CIT_SOURCE_SHA256``,
``BUILD_DIGESTS`` ...). A per-test fixture is too late
for those, so the profile is redirected at conftest import, before any
test module is imported. Each test also gets its own profile so a synthetic
refresh cannot poison another test or an isolated worker subprocess.
"""
import atexit
import gc
import os
import shutil
import tempfile

import pytest

_ISOLATED = tempfile.mkdtemp(prefix='spt-test-localappdata-')
os.environ['LOCALAPPDATA'] = _ISOLATED
atexit.register(shutil.rmtree, _ISOLATED, ignore_errors=True)


@pytest.fixture(autouse=True)
def _isolate_build_pin_profile(monkeypatch, tmp_path):
    """Never share mutable pin evidence between tests, including subprocesses."""
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'test-localappdata'))


@pytest.fixture(autouse=True)
def _no_page_pacing(monkeypatch):
    """Disable inter-page pacing so tests do not spend real time on it.

    Pacing exists to avoid tripping the portal's burst detection; it has no
    bearing on what a capture reads. Tests that assert its behaviour override
    these constants themselves.
    """
    import coretax_browser
    monkeypatch.setattr(coretax_browser, 'TABLE_PAGE_PACING_SECONDS', 0.0)
    monkeypatch.setattr(coretax_browser, 'TABLE_PAGE_PACING_JITTER_SECONDS', 0.0)


@pytest.fixture(autouse=True)
def _collect_test_garbage():
    """Finalize cyclic test garbage on the owning test thread.

    Tk variable finalizers have thread affinity. If cyclic GC later runs on a
    diagnostics sink or browser helper thread, Tcl cross-thread cleanup can
    wait while the test thread is blocked in a flush or browser call. Test
    roots are destroyed by test teardown before this finalizer runs; collect
    their unreachable cycles here instead of on a later worker thread.

    Full-heap collection is the safe default for #540's Tk finalizer hazard.
    It is expensive on large heaps, so skip it unless this test (or a prior
    test in the same process) actually created a Tk root. _tkinter reports a
    live default root while Tk-owned objects exist.
    """
    yield
    tk = __import__("sys").modules.get("tkinter") or __import__("sys").modules.get("_tkinter")
    has_tk_root = bool(getattr(tk, "_default_root", None)) if tk else False
    if has_tk_root:
        gc.collect()
    elif gc.collect(0):
        gc.collect(1)


def pin_override(monkeypatch, pins, *, raising=True):
    """Point the allowlist at fixture digests for one test.

    The per-form validators resolve roles and digests at call time, so a test
    overrides the allowlist rather than a module-level dict. This is the seam
    that replaced monkeypatching ``L*_BUILD_DIGESTS``.

    ``raising`` is accepted so a migrated ``monkeypatch.setattr(..., raising=False)``
    call site keeps its original meaning; ``load_build_pins`` always exists, so
    the flag only has to be tolerated.
    """
    import coretax_build_pins
    monkeypatch.setattr(coretax_build_pins, 'load_build_pins',
                        lambda path=None: dict(pins), raising=raising)
