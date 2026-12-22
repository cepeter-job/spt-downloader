"""Static import-boundary test for the desktop GUI/worker split.

Locks the AGENTS.md desktop boundary and audit finding #3
(docs/audits/2026-12-21-redundancy-and-structure-audit.md, recommendation 3):
the Tk GUI modules stay stdlib/Tk-only and never reach Playwright, openpyxl,
coretax_browser or spt_desktop.output through module-level imports, and only
the owned worker imports spt_desktop.output at module level.

Deferred imports inside function/method bodies are the allowed isolation
mechanism (for example job_pruning, publication_recovery and kkp_ews import
output/coretax_browser lazily), so they are not edges here. This is an AST
scan only: it imports no product module, starts no Tk and needs no browser.
"""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "spt_desktop"

FORBIDDEN_ROOTS = ("playwright", "openpyxl", "coretax_browser")
FORBIDDEN_MODULES = ("spt_desktop.output",)
GUI_ROOTS = (
    "spt_desktop.app",
    "spt_desktop.ui_views",
    "spt_desktop.kkp_window",
    "spt_desktop.controller",
    "spt_gui",
)


def _is_type_checking_if(stmt):
    if not isinstance(stmt, ast.If):
        return False
    test = stmt.test
    return ((isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
            or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"))


def _resolve_import(current_module, node):
    """Absolute dotted module targets for one top-level-ish import node."""
    targets = []
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return targets
    if node.level == 0:
        base = node.module or ""
        if base == "spt_desktop":
            targets.extend(f"spt_desktop.{alias.name}" for alias in node.names)
        elif base:
            targets.append(base)
        return targets
    # Relative import inside the spt_desktop package. level=1 is the current
    # package (spt_desktop); `from . import x` has node.module is None.
    package_parts = current_module.split(".")[:-1]
    if not package_parts and "." not in current_module:
        # A top-level package initializer (e.g. spt_desktop/__init__.py) resolves
        # relative imports against its own package, not an empty parent.
        package_parts = [current_module]
    up = node.level - 1
    base_parts = package_parts[: len(package_parts) - up] if up > 0 else package_parts
    if node.module:
        base_parts = base_parts + node.module.split(".")
        targets.append(".".join(base_parts))
    else:
        targets.extend(".".join(base_parts + [alias.name]) for alias in node.names)
    return targets


def _edges_from_source(source, module_name):
    """Import targets executed at module import time from Python source."""
    tree = ast.parse(source)
    edges = set()

    def walk(statements):
        for stmt in statements:
            # Function/method bodies are deferred imports, not module edges.
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if _is_type_checking_if(stmt):
                # At runtime Python skips the type-only body but executes else.
                walk(stmt.orelse)
                continue
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                edges.update(_resolve_import(module_name, stmt))
                continue
            # Class bodies, runtime if/else, try/except, with and loops execute
            # at import time; descend their statement lists.
            for field in ("body", "orelse", "finalbody"):
                child = getattr(stmt, field, None)
                if isinstance(child, list):
                    walk(child)
            if isinstance(stmt, ast.Try):
                for handler in stmt.handlers:
                    walk(handler.body)

    walk(tree.body)
    return edges


def _module_level_edges(path, module_name):
    """Import targets executed at module import time for one file."""
    return _edges_from_source(path.read_text(encoding="utf-8"), module_name)


def _build_graph():
    modules = {}
    for path in DESKTOP.glob("*.py"):
        # spt_desktop/__init__.py is the package initializer, imported as
        # `spt_desktop`, not `spt_desktop.__init__`.
        module = "spt_desktop" if path.stem == "__init__" else f"spt_desktop.{path.stem}"
        modules[module] = path
    for path in ROOT.glob("*.py"):
        modules[path.stem] = path
    return {name: _module_level_edges(path, name) for name, path in modules.items()}


def _is_forbidden(target):
    if target.split(".")[0] in FORBIDDEN_ROOTS:
        return True
    return any(target == module or target.startswith(module + ".")
               for module in FORBIDDEN_MODULES)


def _package_initializers(module):
    """Package __init__ nodes executed before `module` is imported.

    Importing spt_desktop.app first runs spt_desktop/__init__.py, whose logical
    graph node is the package name `spt_desktop`. The desktop package is flat,
    so only that one initializer exists.
    """
    parts = module.split(".")
    return [".".join(parts[:index]) for index in range(1, len(parts))
            if ".".join(parts[:index]) == "spt_desktop"]


def _forbidden_reach(graph, start):
    """Return (forbidden_module, import_chain) for the first reach, else (None, [])."""
    seen = set()
    parent = {start: None}
    stack = [start]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        # The package initializer runs before any submodule; check it too.
        for init in _package_initializers(current):
            if init not in parent:
                parent[init] = current
                stack.append(init)
        if current != start and _is_forbidden(current):
            chain = []
            node = current
            while node is not None:
                chain.append(node)
                node = parent[node]
            chain.reverse()
            return current, chain
        for nxt in graph.get(current, ()):
            if nxt not in parent:
                parent[nxt] = current
            if nxt not in seen:
                stack.append(nxt)
    return None, []


@pytest.fixture(scope="module")
def graph():
    return _build_graph()


def test_boundary_graph_covers_desktop_package(graph):
    for name in (
        "spt_desktop",
        "spt_desktop.app",
        "spt_desktop.ui_views",
        "spt_desktop.kkp_window",
        "spt_desktop.controller",
        "spt_desktop.worker",
        "spt_desktop.output",
        "spt_gui",
    ):
        assert name in graph, f"import-boundary graph is missing node {name}"


@pytest.mark.parametrize("root", GUI_ROOTS)
def test_gui_roots_have_no_forbidden_module_level_import(graph, root):
    assert root in graph, f"missing GUI root module {root}"
    hit, chain = _forbidden_reach(graph, root)
    assert hit is None, (
        f"{root} reaches forbidden module {hit} through module-level imports: "
        + " -> ".join(chain)
        + ". Keep Playwright/openpyxl/output/coretax_browser out of the Tk process; "
        "defer the import inside the owned worker path instead."
    )


def test_only_worker_imports_output_at_module_level(graph):
    importers = sorted(
        name
        for name, edges in graph.items()
        if (name == "spt_desktop" or name.startswith("spt_desktop."))
        and any(target == "spt_desktop.output" or target.startswith("spt_desktop.output.")
                for target in edges)
    )
    assert importers == ["spt_desktop.worker"], (
        "Only spt_desktop/worker.py may import spt_desktop.output at module level; "
        f"found module-level output importers: {importers}"
    )


def test_type_checking_else_branch_is_a_runtime_edge():
    # The TYPE_CHECKING body is typing-only and skipped; else runs at runtime.
    source = (
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from playwright.sync_api import Browser\n"
        "else:\n"
        "    import openpyxl\n"
    )
    edges = _edges_from_source(source, "spt_desktop.synthetic")
    assert "openpyxl" in edges
    assert "playwright.sync_api" not in edges


def test_package_initializer_forbidden_import_reaches_gui_root():
    # spt_desktop.app has no direct forbidden edge, but importing it first runs
    # spt_desktop/__init__.py (graph node spt_desktop), which imports playwright.
    graph = {
        "spt_desktop": {"playwright.sync_api"},
        "spt_desktop.app": {"spt_desktop.ui_views"},
        "spt_desktop.ui_views": set(),
        "playwright.sync_api": set(),
    }
    hit, chain = _forbidden_reach(graph, "spt_desktop.app")
    assert hit == "playwright.sync_api"
    assert chain[0] == "spt_desktop.app"
    assert "spt_desktop" in chain
    assert chain[-1] == "playwright.sync_api"
