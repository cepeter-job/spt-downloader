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


def test_support_and_observer_fixtures_do_not_import_test_modules():
    files = [ROOT / "support_observer_fixture_data.py"]
    files.extend(sorted(ROOT.glob("*_observer_fixture.py")))
    offenders = {}
    for path in files:
        bad = [name for name in _imported_modules(path) if name == "test" or name.startswith("test_")]
        if bad:
            offenders[path.name] = bad
    assert not offenders, offenders
