"""Static import-boundary test for the desktop GUI/worker split.

Locks the AGENTS.md desktop boundary and audit finding #3
(docs/audits/2026-12-21-redundancy-and-structure-audit.md, recommendation 3):
the Qt GUI modules stay free of Playwright, openpyxl, coretax_browser and
spt_desktop.output through module-level imports, and only the owned worker
imports spt_desktop.output at module level.

Deferred imports inside function/method bodies are the allowed isolation
mechanism (for example job_pruning, publication_recovery and kkp_ews import
output/coretax_browser lazily), so they are not edges here. This is an AST
scan only: it imports no product module, starts no GUI and needs no browser.

Discovery is recursive over the desktop package (#568 slice A): nested
subpackages and every package initializer on an import path are graph nodes,
so a future subpackage cannot smuggle a forbidden module-level import past
this gate the way a flat ``*.py`` glob would miss it.
"""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "spt_desktop"

FORBIDDEN_ROOTS = ("playwright", "openpyxl", "coretax_browser")
FORBIDDEN_MODULES = ("spt_desktop.output",)
GUI_ROOTS = (
    "spt_desktop.qt_app",
    "spt_desktop.qt_workspace",
    "spt_desktop.qt_interactions",
    "spt_desktop.qt_kkp",
    "spt_desktop.qt_audit_program",
    "spt_desktop.qt_settings",
    "spt_desktop.qt_update_notice",
    "spt_desktop.qt_audit_forms",
    "spt_desktop.qt_workspace_storage",
    "spt_desktop.qt_self_test",
    "spt_desktop.qt_merge_sedotan",
    "spt_desktop.controller",
    "spt_qt",
)


def _is_type_checking_if(stmt):
    if not isinstance(stmt, ast.If):
        return False
    test = stmt.test
    return ((isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
            or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"))


def _child_targets(base, node, known_modules):
    """Known submodule children named by a from-import on `base`.

    `from pkg import child` loads pkg, then child when child is a submodule.
    An imported name that is only a symbol (function/class re-export in the
    initializer) is not a known submodule and must not become an edge, or it
    would fabricate forbidden reach. known_modules=None means the caller has
    no graph yet (direct source tests) and every candidate is kept.
    """
    targets = []
    for alias in node.names:
        candidate = f"{base}.{alias.name}" if base else alias.name
        if known_modules is None or candidate in known_modules:
            targets.append(candidate)
    return targets


def _resolve_import(current_module, node, is_package=False, known_modules=None):
    """Absolute dotted module targets for one top-level-ish import node."""
    targets = []
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return targets
    if node.level == 0:
        base = node.module or ""
        if base:
            targets.append(base)
            targets.extend(_child_targets(base, node, known_modules))
        return targets
    # Relative import inside the spt_desktop package. level=1 is the current
    # package; `from . import x` has node.module is None. A package
    # initializer (spt_desktop/__init__.py, spt_desktop/ui/__init__.py, ...)
    # resolves relative imports against its own dotted name, not its parent.
    if is_package:
        package_parts = current_module.split(".")
    else:
        package_parts = current_module.split(".")[:-1]
    if not package_parts:
        # Top-level package initializer without the flag (legacy callers).
        package_parts = [current_module]
    up = node.level - 1
    base_parts = package_parts[: len(package_parts) - up] if up > 0 else package_parts
    base_name = ".".join(base_parts)
    if node.module:
        full_base = f"{base_name}.{node.module}" if base_name else node.module
        targets.append(full_base)
        targets.extend(_child_targets(full_base, node, known_modules))
    else:
        targets.extend(_child_targets(base_name, node, known_modules))
    return targets


def _edges_from_source(source, module_name, is_package=False, known_modules=None):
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
                edges.update(_resolve_import(module_name, stmt, is_package, known_modules))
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


def _module_level_edges(path, module_name, known_modules):
    """Import targets executed at module import time for one file."""
    return _edges_from_source(
        path.read_text(encoding="utf-8"), module_name,
        is_package=path.stem == "__init__",
        known_modules=known_modules,
    )


def _module_name_for(desktop_dir, path):
    """Dotted module name for a file under the desktop package directory.

    Package initializers map to the package name (spt_desktop/ui/__init__.py
    -> spt_desktop.ui); nested modules keep every path component
    (spt_desktop/ui/views.py -> spt_desktop.ui.views).
    """
    parts = list(path.relative_to(desktop_dir.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _build_graph(root=ROOT):
    modules = {}
    desktop = root / "spt_desktop"
    for path in sorted(desktop.rglob("*.py")):
        modules[_module_name_for(desktop, path)] = path
    for path in sorted(root.glob("*.py")):
        modules[path.stem] = path
    known = frozenset(modules)
    return {name: _module_level_edges(path, name, known)
            for name, path in modules.items()}


def _is_forbidden(target):
    if target.split(".")[0] in FORBIDDEN_ROOTS:
        return True
    return any(target == module or target.startswith(module + ".")
               for module in FORBIDDEN_MODULES)


def _package_initializers(graph, module):
    """Package __init__ nodes executed before `module` is imported.

    Importing spt_desktop.qt_app first runs spt_desktop/__init__.py, whose
    logical graph node is the package name `spt_desktop`. Nested packages add
    one initializer per prefix (spt_desktop.ui for spt_desktop.ui.views); only
    prefixes that are graph nodes count as package initializers.
    """
    parts = module.split(".")
    return [prefix for index in range(1, len(parts))
            if (prefix := ".".join(parts[:index])) in graph]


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
        for init in _package_initializers(graph, current):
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
        "spt_desktop.qt_app",
        "spt_desktop.qt_workspace",
        "spt_desktop.qt_interactions",
        "spt_desktop.qt_kkp",
        "spt_desktop.qt_audit_program",
        "spt_desktop.controller",
        "spt_desktop.worker",
        "spt_desktop.output",
        "spt_qt",
    ):
        assert name in graph, f"import-boundary graph is missing node {name}"


@pytest.mark.parametrize("root", GUI_ROOTS)
def test_gui_roots_have_no_forbidden_module_level_import(graph, root):
    assert root in graph, f"missing GUI root module {root}"
    hit, chain = _forbidden_reach(graph, root)
    assert hit is None, (
        f"{root} reaches forbidden module {hit} through module-level imports: "
        + " -> ".join(chain)
        + ". Keep Playwright/openpyxl/output/coretax_browser out of the Qt process; "
        "defer the import inside the owned worker path instead."
    )


def _output_importers(graph):
    return sorted(
        name
        for name, edges in graph.items()
        if (name == "spt_desktop" or name.startswith("spt_desktop."))
        and any(target == "spt_desktop.output" or target.startswith("spt_desktop.output.")
                for target in edges)
    )


def test_only_worker_imports_output_at_module_level(graph):
    importers = _output_importers(graph)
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
    # spt_desktop.qt_app has no direct forbidden edge, but importing it first
    # runs spt_desktop/__init__.py (graph node spt_desktop), which imports playwright.
    graph = {
        "spt_desktop": {"playwright.sync_api"},
        "spt_desktop.qt_app": {"spt_desktop.qt_workspace"},
        "spt_desktop.qt_workspace": set(),
        "playwright.sync_api": set(),
    }
    hit, chain = _forbidden_reach(graph, "spt_desktop.qt_app")
    assert hit == "playwright.sync_api"
    assert chain[0] == "spt_desktop.qt_app"
    assert "spt_desktop" in chain
    assert chain[-1] == "playwright.sync_api"


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_nested_package_initializer_forbidden_import_reaches_gui_root(tmp_path):
    # A flat glob would miss spt_desktop/ui/views.py entirely. Importing it
    # first runs spt_desktop/ui/__init__.py, which imports playwright.
    _write(tmp_path / "spt_desktop/__init__.py", "")
    _write(tmp_path / "spt_desktop/ui/__init__.py", "import playwright.sync_api\n")
    _write(tmp_path / "spt_desktop/ui/views.py", "")
    _write(tmp_path / "spt_desktop/qt_app.py", "from .ui import views\n")
    graph = _build_graph(tmp_path)
    assert "spt_desktop.ui.views" in graph
    hit, chain = _forbidden_reach(graph, "spt_desktop.qt_app")
    assert hit == "playwright.sync_api"
    assert "spt_desktop.ui" in chain


def test_nested_clean_package_has_no_forbidden_reach(tmp_path):
    _write(tmp_path / "spt_desktop/__init__.py", "")
    _write(tmp_path / "spt_desktop/ui/__init__.py", "from . import views\n")
    _write(tmp_path / "spt_desktop/ui/views.py", "import json\n")
    _write(tmp_path / "spt_desktop/qt_app.py", "from .ui import views\n")
    graph = _build_graph(tmp_path)
    assert graph["spt_desktop.ui"] == {"spt_desktop.ui.views"}
    hit, chain = _forbidden_reach(graph, "spt_desktop.qt_app")
    assert hit is None
    assert chain == []


def test_relative_import_from_nested_subpackage_resolves():
    # Graph mode: colors/publish are symbols, not submodules, so they emit
    # no child edges. Without known_modules the resolver keeps every
    # candidate (documented unrestricted mode for direct source tests).
    source = "from .theme import colors\nfrom ..output import publish\n"
    known = frozenset({"spt_desktop.ui.theme", "spt_desktop.output"})
    edges = _edges_from_source(source, "spt_desktop.ui.views", known_modules=known)
    assert edges == {"spt_desktop.ui.theme", "spt_desktop.output"}


def test_nested_package_initializer_relative_import_resolves():
    source = "from . import views\nfrom .. import output\n"
    known = frozenset({"spt_desktop.ui.views", "spt_desktop.output"})
    edges = _edges_from_source(
        source, "spt_desktop.ui", is_package=True, known_modules=known,
    )
    assert edges == {"spt_desktop.ui.views", "spt_desktop.output"}


def test_from_import_child_edge_requires_known_submodule():
    source = "from .ui import views, helper\nfrom spt_desktop.ui import views\n"
    known = frozenset({"spt_desktop.ui", "spt_desktop.ui.views"})
    edges = _edges_from_source(source, "spt_desktop.qt_app", known_modules=known)
    assert edges == {"spt_desktop.ui", "spt_desktop.ui.views"}


@pytest.mark.parametrize("app_source", (
    "from .ui import views\n",
    "from spt_desktop.ui import views\n",
))
def test_nested_child_forbidden_import_reaches_gui_root(tmp_path, app_source):
    # The initializer is empty: the forbidden import lives in the child
    # module that the from-import loads. Emitting only the base package
    # (spt_desktop.ui) would miss it.
    _write(tmp_path / "spt_desktop/__init__.py", "")
    _write(tmp_path / "spt_desktop/ui/__init__.py", "")
    _write(tmp_path / "spt_desktop/ui/views.py", "import playwright\n")
    _write(tmp_path / "spt_desktop/qt_app.py", app_source)
    graph = _build_graph(tmp_path)
    assert graph["spt_desktop.qt_app"] >= {"spt_desktop.ui", "spt_desktop.ui.views"}
    hit, chain = _forbidden_reach(graph, "spt_desktop.qt_app")
    assert hit == "playwright"
    assert "spt_desktop.ui.views" in chain


def test_imported_symbol_from_clean_initializer_is_not_a_child_edge(tmp_path):
    _write(tmp_path / "spt_desktop/__init__.py", "")
    _write(tmp_path / "spt_desktop/ui/__init__.py", "def helper():\n    return None\n")
    _write(tmp_path / "spt_desktop/ui/views.py", "import playwright\n")
    _write(tmp_path / "spt_desktop/qt_app.py", "from .ui import helper\n")
    graph = _build_graph(tmp_path)
    assert "spt_desktop.ui.helper" not in graph["spt_desktop.qt_app"]
    hit, chain = _forbidden_reach(graph, "spt_desktop.qt_app")
    assert hit is None
    assert chain == []


def test_nested_relative_output_import_is_detected(tmp_path):
    _write(tmp_path / "spt_desktop/__init__.py", "")
    _write(tmp_path / "spt_desktop/output.py", "")
    _write(tmp_path / "spt_desktop/ui/__init__.py", "")
    _write(tmp_path / "spt_desktop/ui/views.py", "from ..output import publish\n")
    _write(tmp_path / "spt_desktop/qt_app.py", "from .ui import views\n")
    _write(tmp_path / "spt_desktop/worker.py", "from .output import publish\n")
    graph = _build_graph(tmp_path)
    assert _output_importers(graph) == ["spt_desktop.ui.views", "spt_desktop.worker"]
