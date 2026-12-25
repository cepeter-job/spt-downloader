"""Source/import boundary: support and observer fixtures must not import test modules."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "tests"


def _imported_modules(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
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
        for module in _imported_modules(path):
            if module == "test" or module.startswith("test_"):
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
              if module == "test" or module.startswith("test_")]
    assert not direct, direct
    # Transitive closure for the decoupled observer-fixture dependency graph.
    closure_files = [ROOT / "support_observer_fixture_data.py",
                     ROOT / "l1d_observer_fixture.py", ROOT / "l7_observer_fixture.py",
                     ROOT / "l8_observer_fixture.py", ROOT / "pph21_observer_fixture.py",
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
