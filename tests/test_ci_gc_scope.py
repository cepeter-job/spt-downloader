import gc
import weakref

import pytest

import conftest


class _Node:
    def __init__(self):
        self.self = self


def test_collect_test_garbage_full_collects_when_tk_root_exists(monkeypatch):
    calls = []

    def fake_collect(gen=None):
        calls.append(gen)
        return 0

    fake_tk = type('Tk', (), {'_default_root': object()})()
    monkeypatch.setitem(__import__('sys').modules, 'tkinter', fake_tk)
    monkeypatch.setattr(conftest.gc, 'collect', fake_collect)

    gen = conftest._collect_test_garbage.__wrapped__()
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert calls == [None]


def test_collect_test_garbage_non_tk_uses_cheap_sweep(monkeypatch):
    calls = []

    def fake_collect(gen=None):
        calls.append(gen)
        return 1 if gen == 0 else 0

    fake_tk = type('Tk', (), {'_default_root': None})()
    monkeypatch.setitem(__import__('sys').modules, 'tkinter', fake_tk)
    monkeypatch.setattr(conftest.gc, 'collect', fake_collect)

    gen = conftest._collect_test_garbage.__wrapped__()
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert calls == [0, 1]


def test_collect_test_garbage_collects_promoted_cycles_when_no_tk_root():
    # Real GC behavior: no Tk root => cheap path still finalizes unreachable
    # fresh cycles on the owning test thread.
    gen = conftest._collect_test_garbage.__wrapped__()
    next(gen)

    gc.collect()
    obj = _Node()
    ref = weakref.ref(obj)
    del obj
    with pytest.raises(StopIteration):
        next(gen)
    assert ref() is None
