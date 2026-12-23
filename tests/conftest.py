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
import re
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


_TK_RISK_CACHE = {}
# Conservative: any token that can indicate Tk/GUI ownership or an entry point
# that may create Tk objects. Unknown modules default to full collection.
_TK_RISK_TOKENS = (
    'tkinter',
    '_tkinter',
    'support_gui',
    'support_mode_gui',
    'spt_gui',
    'desktop_gui',
    'spt_desktop',
    'Tk(',
    'tk.Tk',
)
_SUPPORT_IMPORT = __import__('re').compile(
    r'(?m)^\s*(?:from\s+(?:tests\.)?|import\s+)(support_\w+)'
)


def _module_tk_risk(path):
    """Conservative source scan: may this test module own Tk resources?

    Returns True for unknown/unreadable paths and for modules that mention a
    Tk/GUI token directly or import a local support module that does.
    False means the module is proven non-Tk by this scan.
    """
    if not path:
        return True
    cached = _TK_RISK_CACHE.get(path)
    if cached is not None:
        return cached
    try:
        with open(path, encoding='utf-8', errors='replace') as handle:
            source = handle.read()
    except OSError:
        _TK_RISK_CACHE[path] = True
        return True
    risky = any(token in source for token in _TK_RISK_TOKENS)
    if not risky:
        base = __import__('os').path.dirname(path)
        for match in _SUPPORT_IMPORT.finditer(source):
            support_path = __import__('os').path.join(base, match.group(1) + '.py')
            if _module_tk_risk(support_path):
                risky = True
                break
    _TK_RISK_CACHE[path] = risky
    return risky


def pytest_collection_modifyitems(config, items):
    """Mark only proven-non-Tk modules for the cheap GC path."""
    for item in items:
        module = getattr(item, 'module', None)
        path = getattr(module, '__file__', None)
        if not _module_tk_risk(path):
            item.add_marker(pytest.mark.non_tk_gc)


@pytest.fixture(autouse=True)
def _collect_test_garbage(request):
    """Finalize cyclic test garbage on the owning test thread.

    Tk variable finalizers have thread affinity. If cyclic GC later runs on a
    diagnostics sink or browser helper thread, Tcl cross-thread cleanup can
    wait while the test thread is blocked in a flush or browser call. Test
    roots are destroyed by test teardown before this finalizer runs; collect
    their unreachable cycles here instead of on a later worker thread.

    Full-heap collection is the safe default for #540's Tk finalizer hazard.
    Modules proven by a conservative source scan to never touch Tk/GUI entry
    points take a cheap young-generation sweep and a gen1 follow-up only when
    gen0 found garbage. Unknown module paths keep the full collection.
    """
    yield
    if request.node.get_closest_marker('non_tk_gc'):
        if gc.collect(0):
            gc.collect(1)
        return
    gc.collect()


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
