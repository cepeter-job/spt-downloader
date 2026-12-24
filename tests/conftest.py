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
import weakref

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


_TK_GC = {
    "seen_tk_entrypoint": False,
    "installed": False,
    "live_roots": weakref.WeakSet(),
}


def _install_tk_gc_probe():
    """Observe actual Tk root entry points; do not guess from source tokens.

    The probe marks Tk ownership when tkinter.Tk is constructed and tracks
    each root until it is collected. This is an auditable runtime signal tied
    to the real Tk entry point, including indirect helpers (e.g.
    self_test/support_gui) that create roots.
    """
    if _TK_GC["installed"]:
        return
    try:
        import tkinter as tk
    except Exception:
        _TK_GC["installed"] = True
        return
    orig_init = tk.Tk.__init__

    def tracked_init(self, *args, **kwargs):
        _TK_GC["seen_tk_entrypoint"] = True
        _TK_GC["live_roots"].add(self)
        return orig_init(self, *args, **kwargs)

    tk.Tk.__init__ = tracked_init
    _TK_GC["installed"] = True


_install_tk_gc_probe()


def _tk_state_live():
    """True while any Tk root may still own objects in this process.

    ``_default_root`` is maintained by ``tkinter`` (not the C extension
    ``_tkinter``), and only covers default-root mode. Non-default roots
    (``tk.NoDefaultRoot()``) and roots that survive a fixture teardown are
    tracked through the weak set populated by the probe. A root stays tracked
    until the root object itself dies: ``destroy()`` clears the default root
    but does not release the Tcl interpreter or surviving Tk-owned objects
    (StringVar, widgets), which keep the root alive. A failed ``destroy()``
    also leaves the root tracked. Any probe failure is treated as live Tk
    state so the full-GC fallback stays conservative.
    """
    try:
        import tkinter as tk

        if getattr(tk, "_default_root", None) is not None:
            return True
    except Exception:
        return True
    live_roots = _TK_GC.get("live_roots")
    if live_roots is None:
        return False
    return any(True for _ in live_roots)


def _tk_gc_needed():
    """Full GC when Tk ownership was observed or Tk state is still live.

    The seen flag covers destroyed-root cycles: a test may destroy its root
    before teardown, leaving unreachable Tk-owned cycles that still need full
    collection on the test thread (#540). Live Tk state (default root, a
    surviving root reused by a later test, or a failed probe) keeps full
    collection on every teardown until that lifetime is proved ended.
    """
    return _TK_GC["seen_tk_entrypoint"] or _tk_state_live()


@pytest.fixture(autouse=True)
def _collect_test_garbage():
    """Finalize cyclic test garbage on the owning test thread.

    Tk variable finalizers have thread affinity. If cyclic GC later runs on a
    diagnostics sink or browser helper thread, Tcl cross-thread cleanup can
    wait while the test thread is blocked in a flush or browser call. Test
    roots are destroyed by test teardown before this finalizer runs; collect
    their unreachable cycles here instead of on a later worker thread.

    Full-heap collection is the safe default for #540's Tk finalizer hazard.
    It runs when an actual Tk root entry point was observed in this process or
    any Tk root may still be live. The seen flag is cleared only once no live
    Tk state remains, so a root reused across tests keeps full collection.
    Pure non-Tk tests take a cheap gen0/gen1 sweep (gen1 only when gen0 found
    garbage).
    """
    yield
    if _tk_gc_needed():
        gc.collect()
        if not _tk_state_live():
            _TK_GC["seen_tk_entrypoint"] = False
        return
    if gc.collect(0):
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
