"""Ruff C901 complexity ratchet measured from immutable committed bytes."""
from collections import Counter
import argparse
import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "tests" / "c901_ratchet_baseline.json"
MAX_COMPLEXITY = 10


def evaluate_c901_ratchet(current_counts, legacy_units):
    """Compare Ruff C901 violation multiplicity against baseline counts."""
    legacy = {key: entry["count"] for key, entry in legacy_units.items()}
    violations = []
    stale = []
    for key in sorted(set(legacy) | set(current_counts)):
        current = current_counts.get(key, 0)
        allowed = legacy.get(key, 0)
        if current > allowed:
            violations.append((key, current, allowed))
        elif current < allowed:
            stale.append(key)
    return violations, stale


def _resolve_commit(root, revision):
    return subprocess.check_output(
        ["git", "rev-parse", "--verify", f"{revision}^{{commit}}"],
        cwd=root, text=True).strip()


def _ruff_diagnostics(source_root, ruff):
    proc = subprocess.run(
        [*ruff, "check", "--isolated", "--select", "C901", "--output-format", "json", "."],
        cwd=source_root, capture_output=True, text=True)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"ruff C901 failed rc={proc.returncode}: {proc.stderr[-400:]}")
    diagnostics = json.loads(proc.stdout or "[]")
    return [row for row in diagnostics if row.get("code") == "C901"]


def _qualified_names(path):
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    names = {}

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names[child.lineno] = ".".join(scope + [child.name])
                visit(child, scope + [child.name])
            elif isinstance(child, ast.ClassDef):
                visit(child, scope + [child.name])
            else:
                visit(child, scope)

    visit(tree, [])
    return names


def measure_c901(root=ROOT, revision="HEAD", *, ruff=None):
    """Measure committed C901 violations keyed by file::function::qualified-name."""
    commit = _resolve_commit(root, revision)
    command = list(ruff) if ruff is not None else [sys.executable, "-m", "ruff"]
    with tempfile.TemporaryDirectory(prefix="spt-c901-") as tmp:
        archive = Path(tmp) / "source.zip"
        with archive.open("wb") as handle:
            subprocess.run(["git", "archive", "--format=zip", commit], cwd=root,
                           stdout=handle, check=True)
        source_root = Path(tmp) / "source"
        source_root.mkdir()
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(source_root)
        entries = {}
        names_by_file = {}
        for row in _ruff_diagnostics(source_root, command):
            relative = Path(row["filename"]).resolve().relative_to(source_root.resolve()).as_posix()
            if relative not in names_by_file:
                names_by_file[relative] = _qualified_names(source_root / relative)
            fallback = row["message"].split("`", 2)[1]
            name = names_by_file[relative].get(row["location"]["row"], fallback)
            complexity = int(row["message"].rsplit("(", 1)[1].split(" ", 1)[0])
            key = f"{relative}::function::{name}"
            entry = entries.setdefault(key, {"count": 0, "complexity": 0})
            entry["count"] += 1
            entry["complexity"] = max(entry["complexity"], complexity)
    return entries


def current_c901_counts(root=ROOT, revision="HEAD", *, ruff=None):
    return Counter({
        key: entry["count"]
        for key, entry in measure_c901(root, revision, ruff=ruff).items()
    })


def build_baseline(root=ROOT, revision="HEAD", *, ruff=None):
    commit = _resolve_commit(root, revision)
    entries = measure_c901(root, commit, ruff=ruff)
    return {
        "schema": 1,
        "metric": (
            "Ruff C901 McCabe complexity > 10 measured with "
            "`ruff check --isolated --select C901` over immutable committed git bytes."
        ),
        "scope": (
            "All committed .py files at baseline_revision; keyed by exact "
            "file::function::qualified-name with multiplicity and maximum observed complexity."
        ),
        "baseline_revision": commit,
        "threshold_complexity": MAX_COMPLEXITY,
        "policy": (
            "Existing C901 violations are grandfathered by exact key and baseline count. "
            "A candidate fails when a key has more C901 violations than its baseline count, "
            "including a new complex function or an extra duplicate definition. Growth of "
            "an existing grandfathered definition keeps the same key and count and is allowed. "
            "Fewer current violations than baseline are stale, not failures. Regenerate only "
            "from committed bytes with reviewed approval; never hand-edit to admit new violations."
        ),
        "violation_count": sum(entry["count"] for entry in entries.values()),
        "violations": dict(sorted(entries.items())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--output", type=Path, default=BASELINE_PATH)
    args = parser.parse_args()
    data = build_baseline(ROOT, args.revision)
    args.output.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"revision": data["baseline_revision"],
                      "violations": data["violation_count"]}))


if __name__ == "__main__":
    main()
