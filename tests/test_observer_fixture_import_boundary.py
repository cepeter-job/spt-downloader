"""Source/import boundary: support and observer fixtures must not import test modules."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "tests"


def _package_parts(path, root):
    """Dotted package parts of the importer's directory below `root`."""
    try:
        relative = Path(path).resolve().relative_to(Path(root).resolve())
    except ValueError:
        return []
    return [] if relative.parent == Path(".") else list(relative.parent.parts)


def _imported_modules(path, root=ROOT, resolve=None):
    resolve = resolve or (lambda module: _local_module_path(module, root))
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    package = _package_parts(path, root)
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                keep = max(len(package) - (node.level - 1), 0)
                base_parts = package[:keep] + (node.module.split(".") if node.module else [])
            elif node.module:
                base_parts = node.module.split(".")
            else:
                continue
            base = ".".join(base_parts)
            if base:
                names.append(base)
            # `from pkg import child` also loads child when child is a
            # submodule; symbol-only names resolve to no file and must not
            # become edges. Namespace packages have no __init__ to walk
            # through, so the child edge is the only way in.
            for alias in node.names:
                if alias.name == "*":
                    continue
                candidate = f"{base}.{alias.name}" if base else alias.name
                if resolve(candidate) is not None:
                    names.append(candidate)
    return names


def _local_module_path(module, root=ROOT):
    relative = Path(module.replace(".", "/") + ".py")
    candidate = root / relative
    if candidate.exists():
        return candidate
    package_init = root / module.replace(".", "/") / "__init__.py"
    if package_init.exists():
        return package_init
    return None


def _is_test_module(module):
    tail = module.split(".")[-1]
    return tail == "test" or tail.startswith("test_")


def reachable_test_imports(start_paths, *, root=ROOT, resolver=None):
    """Walk reachable local modules; return (importer, test_module) violations."""
    resolve = resolver or (lambda module: _local_module_path(module, root))
    visited = set()
    violations = []
    stack = [Path(path) for path in start_paths]
    while stack:
        path = stack.pop()
        if path in visited:
            continue
        visited.add(path)
        for module in _imported_modules(path, root=root, resolve=resolve):
            if _is_test_module(module):
                violations.append((path.name, module))
            local = resolve(module)
            if local is not None and local not in visited:
                stack.append(local)
    return violations


def test_support_and_observer_fixtures_have_no_reachable_test_imports():
    # Direct boundary for every observer/support entry point.
    direct_files = [ROOT / "support_observer_fixture_data.py"]
    direct_files.extend(sorted(ROOT.glob("*_observer_fixture.py")))
    direct_files.extend(sorted((ROOT / "support").glob("*_observer_fixture.py")))
    direct = [(path.name, module) for path in direct_files for module in _imported_modules(path)
              if _is_test_module(module)]
    assert not direct, direct
    # Transitive closure for the decoupled observer-fixture dependency graph.
    closure_files = [ROOT / "support_observer_fixture_data.py",
                     ROOT / "l1d_observer_fixture.py", ROOT / "l7_observer_fixture.py",
                     ROOT / "l8_observer_fixture.py",
                     ROOT / "support" / "pph21_observer_fixture.py",
                     ROOT / "support" / "unifikasi_observer_fixture.py"]
    violations = reachable_test_imports(closure_files)
    assert not violations, violations


def test_closure_walk_detects_deliberately_indirect_test_import(tmp_path):
    intermediate = tmp_path / "intermediate_fixture.py"
    intermediate.write_text("from test_hidden import value\n", encoding="utf-8")
    start = tmp_path / "observer_fixture.py"
    start.write_text("import intermediate_fixture\n", encoding="utf-8")

    def resolver(module):
        candidate = tmp_path / (module.replace(".", "/") + ".py")
        return candidate if candidate.exists() else None

    violations = reachable_test_imports([start], root=tmp_path, resolver=resolver)
    assert violations == [("intermediate_fixture.py", "test_hidden")]


def test_closure_walk_detects_namespace_child_import(tmp_path):
    # `from support import child` records only the namespace package, which
    # has no __init__.py to resolve; the known-child edge is the only way in.
    pkg = tmp_path / "support"
    pkg.mkdir()
    (pkg / "child_fixture.py").write_text("from test_hidden import value\n", encoding="utf-8")
    start = tmp_path / "observer_fixture.py"
    start.write_text("from support import child_fixture\n", encoding="utf-8")
    violations = reachable_test_imports([start], root=tmp_path)
    assert violations == [("child_fixture.py", "test_hidden")]


def test_closure_walk_detects_relative_child_import(tmp_path):
    pkg = tmp_path / "support"
    pkg.mkdir()
    (pkg / "child_fixture.py").write_text("import test_hidden\n", encoding="utf-8")
    start = pkg / "observer_fixture.py"
    start.write_text("from . import child_fixture\n", encoding="utf-8")
    violations = reachable_test_imports([start], root=tmp_path)
    assert violations == [("child_fixture.py", "test_hidden")]


def test_closure_walk_allows_symbol_only_package_imports(tmp_path):
    pkg = tmp_path / "support"
    pkg.mkdir()
    (pkg / "clean_fixture.py").write_text("def helper():\n    return None\n", encoding="utf-8")
    start = tmp_path / "observer_fixture.py"
    start.write_text(
        "from support import helper\n"
        "from support.clean_fixture import helper as other\n"
        "import support.clean_fixture\n",
        encoding="utf-8",
    )
    inner = pkg / "inner_observer_fixture.py"
    inner.write_text("from . import helper\nfrom .clean_fixture import helper as again\n", encoding="utf-8")
    violations = reachable_test_imports([start, inner], root=tmp_path)
    assert violations == []
