import gc
import weakref

import pytest

import conftest


class _Node:
    def __init__(self):
        self.self = self


def test_module_tk_risk_unknown_or_unreadable_defaults_to_full(monkeypatch):
    assert conftest._module_tk_risk(None) is True
    assert conftest._module_tk_risk('') is True
    assert conftest._module_tk_risk('C:/definitely/missing/test_mod.py') is True

    real_open = open

    def boom(path, *args, **kwargs):
        if str(path).endswith('locked.py'):
            raise OSError('locked')
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr('builtins.open', boom)
    conftest._TK_RISK_CACHE.pop('C:/tmp/locked.py', None)
    assert conftest._module_tk_risk('C:/tmp/locked.py') is True


def test_module_tk_risk_marks_direct_and_indirect_tk_modules(tmp_path):
    plain = tmp_path / 'test_plain.py'
    plain.write_text('def test_x():\n    assert 1\n', encoding='utf-8')
    direct = tmp_path / 'test_direct.py'
    direct.write_text('import tkinter as tk\n', encoding='utf-8')
    helper = tmp_path / 'support_gui.py'
    helper.write_text('import tkinter as tk\n', encoding='utf-8')
    indirect = tmp_path / 'test_indirect.py'
    indirect.write_text('from support_gui import window\n', encoding='utf-8')
    desktop = tmp_path / 'test_desktop.py'
    desktop.write_text('from spt_desktop.runtime import x\n', encoding='utf-8')

    conftest._TK_RISK_CACHE.clear()
    assert conftest._module_tk_risk(str(plain)) is False
    assert conftest._module_tk_risk(str(direct)) is True
    assert conftest._module_tk_risk(str(indirect)) is True
    assert conftest._module_tk_risk(str(desktop)) is True


def test_collect_test_garbage_full_collects_promoted_cycles_for_risky_modules():
    class Item:
        def get_closest_marker(self, name):
            return None

    class Request:
        node = Item()

    gen = conftest._collect_test_garbage.__wrapped__(Request())
    next(gen)

    gc.collect()
    gc.disable()
    try:
        obj = _Node()
        ref = weakref.ref(obj)
        gc.collect(0)  # promote to gen1
        gc.collect(1)  # promote to gen2 while still reachable
        del obj
        # gen0 sweep misses old-gen garbage; fixture must do a full collect.
        with pytest.raises(StopIteration):
            next(gen)
        assert ref() is None
    finally:
        gc.enable()


def test_collect_test_garbage_non_tk_uses_cheap_sweep(monkeypatch):
    class Marker:
        pass

    class Item:
        def get_closest_marker(self, name):
            return Marker() if name == 'non_tk_gc' else None

    class Request:
        node = Item()

    calls = []

    def fake_collect(gen=None):
        calls.append(gen)
        return 1 if gen == 0 else 0

    monkeypatch.setattr(conftest.gc, 'collect', fake_collect)
    gen = conftest._collect_test_garbage.__wrapped__(Request())
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert calls == [0, 1]
