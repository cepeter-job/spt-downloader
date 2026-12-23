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


_TK_MODULE_CACHE = {}
_TK_TOKENS = ('tkinter', 'support_gui', 'support_mode_gui', '_tkinter')


def _module_uses_tk(path):
    """Cheap source scan: does this test module touch Tk or a real-Tk helper?"""
    if path not in _TK_MODULE_CACHE:
        try:
            with open(path, encoding='utf-8', errors='replace') as handle:
                source = handle.read()
        except OSError:
            _TK_MODULE_CACHE[path] = True  # unknown: keep the safe default
        else:
            _TK_MODULE_CACHE[path] = any(token in source for token in _TK_TOKENS)
    return _TK_MODULE_CACHE[path]


def pytest_collection_modifyitems(config, items):
    """Mark Tk-touching modules so the full GC walk runs only where needed."""
    for item in items:
        module = getattr(item, 'module', None)
        path = getattr(module, '__file__', None)
        if path and _module_uses_tk(path):
            item.add_marker(pytest.mark.tk_gc)


@pytest.fixture(autouse=True)
def _collect_test_garbage(request):
    """Finalize cyclic test garbage on the owning test thread.

    Tk variable finalizers have thread affinity. If cyclic GC later runs on a
    diagnostics sink or browser helper thread, Tcl cross-thread cleanup can
    wait while the test thread is blocked in a flush or browser call. Test
    roots are destroyed by test teardown before this finalizer runs; collect
    their unreachable cycles here instead of on a later worker thread.

    A full collection walks the whole live heap, so it runs only for tests
    whose module touches Tk. Every other test still gets the cheap young
    generation sweep, which finalizes fresh cycles on the owning thread.
    """
    yield
    n = gc.collect(0)
    if request.node.get_closest_marker('tk_gc'):
        gc.collect()
    elif n:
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
