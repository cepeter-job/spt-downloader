import gc
import subprocess
import sys
import textwrap
import weakref
from pathlib import Path

import pytest

import conftest


class _Node:
    def __init__(self):
        self.self = self


def test_non_tk_path_uses_cheap_sweep(monkeypatch):
    calls = []

    def fake_collect(gen=None):
        calls.append(gen)
        return 1 if gen == 0 else 0

    monkeypatch.setattr(conftest, '_TK_GC', {'seen_tk_entrypoint': False, 'installed': True})
    monkeypatch.setattr(conftest.gc, 'collect', fake_collect)
    monkeypatch.setattr(conftest, '_tk_gc_needed', lambda: False)

    gen = conftest._collect_test_garbage.__wrapped__()
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert calls == [0, 1]


def test_tk_entrypoint_observed_triggers_full_gc(monkeypatch):
    calls = []
    state = {'seen_tk_entrypoint': True, 'installed': True}

    def fake_collect(gen=None):
        calls.append(gen)
        return 0

    monkeypatch.setattr(conftest, '_TK_GC', state)
    monkeypatch.setattr(conftest.gc, 'collect', fake_collect)

    gen = conftest._collect_test_garbage.__wrapped__()
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert calls == [None]
    assert state['seen_tk_entrypoint'] is False


def test_real_tk_root_sets_entrypoint_flag(monkeypatch):
    tk = pytest.importorskip('tkinter')
    state = {'seen_tk_entrypoint': False, 'installed': True}
    monkeypatch.setattr(conftest, '_TK_GC', state)

    root = tk.Tk()
    try:
        assert state['seen_tk_entrypoint'] is True
    finally:
        root.destroy()

    # destroyed root: flag still set so teardown does full GC on test thread
    assert state['seen_tk_entrypoint'] is True


def test_full_gc_collects_promoted_cycle_after_destroyed_tk_root(monkeypatch):
    tk = pytest.importorskip('tkinter')
    state = {'seen_tk_entrypoint': False, 'installed': True}
    monkeypatch.setattr(conftest, '_TK_GC', state)

    gc.collect()
    root = tk.Tk()
    try:
        obj = _Node()
        ref = weakref.ref(obj)
        gc.collect(0)
        gc.collect(0)
        del obj
        # promote to old gen; gen0 alone must not prove absence
        assert gc.collect(0) == 0
        assert ref() is not None
    finally:
        root.destroy()

    assert state['seen_tk_entrypoint'] is True
    gen = conftest._collect_test_garbage.__wrapped__()
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert ref() is None
    assert state['seen_tk_entrypoint'] is False


def test_indirect_tk_entrypoint_routes_to_full_gc(tmp_path):
    # Collection-level routing via actual Tk constructor, not source scan.
    (tmp_path / 'conftest.py').write_text(
        Path(conftest.__file__).read_text(encoding='utf-8'), encoding='utf-8'
    )
    (tmp_path / 'tk_helper.py').write_text(
        textwrap.dedent(
            '''
            def make_root():
                import tkinter as tk
                root = tk.Tk()
                root.withdraw()
                return root
            '''
        ),
        encoding='utf-8',
    )
    (tmp_path / 'test_tk_indirect.py').write_text(
        textwrap.dedent(
            '''
            import tk_helper

            def test_indirect():
                root = tk_helper.make_root()
                root.destroy()
            '''
        ),
        encoding='utf-8',
    )
    (tmp_path / 'test_plain.py').write_text(
        textwrap.dedent(
            '''
            def test_plain():
                assert 1 + 1 == 2
            '''
        ),
        encoding='utf-8',
    )
    (tmp_path / 'assert_plugin.py').write_text(
        textwrap.dedent(
            '''
            import gc, json, os
            results = {}
            current = {'name': None}
            orig = gc.collect
            _sentinel = object()

            def tracking(gen=_sentinel):
                name = current['name']
                if name:
                    results.setdefault(name, []).append(None if gen is _sentinel else gen)
                return orig() if gen is _sentinel else orig(gen)

            gc.collect = tracking

            def pytest_runtest_setup(item):
                current['name'] = item.name
            def pytest_runtest_call(item):
                current['name'] = item.name
            def pytest_runtest_teardown(item, nextitem):
                current['name'] = item.name

            def pytest_sessionfinish(session):
                path = os.environ.get('GCRESULT_PATH')
                if path:
                    with open(path, 'w', encoding='utf-8') as f:
                        json.dump(results, f)
            '''
        ),
        encoding='utf-8',
    )

    out = tmp_path / 'gcresult.json'
    env = dict(__import__('os').environ)
    env['GCRESULT_PATH'] = str(out)
    repo = str(Path(conftest.__file__).resolve().parent.parent)
    parts = [str(tmp_path), repo]
    existing_pp = env.get('PYTHONPATH', '')
    if existing_pp:
        parts.append(existing_pp)
    env['PYTHONPATH'] = __import__('os').pathsep.join(parts)
    proc = subprocess.run(
        [sys.executable, '-m', 'pytest', '-q', '-p', 'assert_plugin',
         'test_tk_indirect.py', 'test_plain.py'],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    import json
    results = json.loads(out.read_text(encoding='utf-8'))

    # Indirect Tk root creation => full GC.
    assert any(g is None or g == 2 for g in results['test_indirect'])
    # Pure non-Tk test => cheap gen0 sweep (no full GC required).
    assert 0 in results['test_plain']
    assert not any(g is None or g == 2 for g in results['test_plain'])
