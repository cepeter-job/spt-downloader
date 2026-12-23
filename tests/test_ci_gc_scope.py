import gc
import json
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


def test_unclassified_default_is_full_gc(monkeypatch):
    calls = []

    def fake_collect(gen=None):
        calls.append(gen)
        return 0

    monkeypatch.setattr(conftest.gc, "collect", fake_collect)
    marker = type("M", (), {"get_closest_marker": staticmethod(lambda name: None)})()
    request = type("R", (), {"node": marker})()

    gen = conftest._collect_test_garbage.__wrapped__(request)
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert calls == [None]


@pytest.mark.non_tk_gc
def test_explicit_non_tk_marker_uses_cheap_sweep(monkeypatch):
    calls = []

    def fake_collect(gen=None):
        calls.append(gen)
        return 1 if gen == 0 else 0

    monkeypatch.setattr(conftest.gc, "collect", fake_collect)
    marker = type("M", (), {"get_closest_marker": staticmethod(lambda name: object())})()
    request = type("R", (), {"node": marker})()

    gen = conftest._collect_test_garbage.__wrapped__(request)
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert calls == [0, 1]


def test_full_gc_collects_promoted_old_gen_cycle_for_unclassified():
    # Reviewer case: gen0 returning 0 is not proof old-gen garbage is absent.
    # Unclassified tests take full collection.
    gc.collect()
    obj = _Node()
    ref = weakref.ref(obj)
    gc.collect(0)
    gc.collect(0)
    del obj
    assert gc.collect(0) == 0
    assert ref() is not None

    marker = type("M", (), {"get_closest_marker": staticmethod(lambda name: None)})()
    request = type("R", (), {"node": marker})()
    gen = conftest._collect_test_garbage.__wrapped__(request)
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert ref() is None


def test_collection_routing_marker_is_explicit_not_source_inferred(tmp_path):
    """Collection-level routing: marker => cheap path; no marker => full GC.

    Unmarked module imports an alias from another test module (indirect import
    case). No source scan => no false proven non-Tk classification.
    """
    (tmp_path / "conftest.py").write_text(
        Path(conftest.__file__).read_text(encoding="utf-8"), encoding="utf-8"
    )
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\nmarkers=['non_tk_gc: audited opt-in']\n",
        encoding="utf-8",
    )
    (tmp_path / "test_marked_non_tk.py").write_text(
        textwrap.dedent(
            """
            import pytest

            @pytest.mark.non_tk_gc
            def test_marked():
                pass
            """
        ),
        encoding="utf-8",
    )
    (tmp_path / "test_unmarked_alias.py").write_text(
        textwrap.dedent(
            """
            import test_marked_non_tk as alias_mod  # alias/import, not proof of Tk safety

            def test_unmarked():
                assert alias_mod.__name__ == 'test_marked_non_tk'
            """
        ),
        encoding="utf-8",
    )
    (tmp_path / "assert_plugin.py").write_text(
        textwrap.dedent(
            """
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
            """
        ),
        encoding="utf-8",
    )

    out = tmp_path / "gcresult.json"
    env = dict(__import__("os").environ)
    env["GCRESULT_PATH"] = str(out)
    repo = str(Path(conftest.__file__).resolve().parent.parent)
    parts = [str(tmp_path), repo]
    existing_pp = env.get("PYTHONPATH", "")
    if existing_pp:
        parts.append(existing_pp)
    env["PYTHONPATH"] = __import__("os").pathsep.join(parts)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "assert_plugin",
            "test_marked_non_tk.py",
            "test_unmarked_alias.py",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    results = json.loads(out.read_text(encoding="utf-8"))

    # Marked test: cheap gen0 sweep (+ gen1 only if gen0 found garbage).
    assert results["test_marked"][0] == 0
    assert set(results["test_marked"]).issubset({0, 1})
    assert results["test_marked"] != [None]

    # Unmarked test: full collection, even though it imports an alias from a
    # non-Tk-marked test module.
    assert results["test_unmarked"] == [None]
