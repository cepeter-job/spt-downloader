"""Complexity ratchet: block new or more complex C901 violations.

Ruff C901 is deliberately not selected in ``ruff.toml`` and no per-file C901
ignores remain. The 427 baseline violations at ``a99e94b`` are grandfathered in
``tests/complexity_ratchet_baseline.json``; this test re-runs ruff with
``--isolated --select C901`` and fails only on delta: a new over-threshold
function, a second definition sharing a grandfathered qualified name, or a
higher complexity than the baseline maximum. Growth of an existing
grandfathered definition keeps its key/count and is allowed.

The gate contract and regeneration procedure live in
``docs/contracts/verification.md``.
"""
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUFF_TOML = ROOT / "ruff.toml"
BASELINE_PATH = ROOT / "tests" / "complexity_ratchet_baseline.json"
THRESHOLD = 10
COMPLEX_SOURCE = '''\
def complicated(xs):
    total = 0
    for x in xs:
        if x == 1:
            total += 1
        if x == 2:
            total += 2
        if x == 3:
            total += 3
        if x == 4:
            total += 4
        if x == 5:
            total += 5
        if x == 6:
            total += 6
        if x == 7:
            total += 7
        if x == 8:
            total += 8
        if x == 9:
            total += 9
        if x == 10:
            total += 10
        if x == 11:
            total += 11
        if x == 12:
            total += 12
    return total
'''


def _ruff_command():
    exe = shutil.which("ruff")
    if exe:
        return [exe]
    try:
        probe = subprocess.run([sys.executable, "-m", "ruff", "--version"],
                               capture_output=True, text=True)
    except OSError:
        return None
    return [sys.executable, "-m", "ruff"] if probe.returncode == 0 else None


def _parse_diagnostics(proc, root):
    if proc.returncode not in (0, 1):
        raise AssertionError(
            f"ruff failed with rc={proc.returncode}: {proc.stderr[-400:]}"
        )
    try:
        diagnostics = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        raise AssertionError(
            f"ruff produced no JSON: rc={proc.returncode} stderr={proc.stderr[-400:]}"
        )
    root = Path(root).resolve()
    counts = Counter()
    maxima = {}
    for diag in diagnostics:
        if diag.get("code") != "C901":
            continue
        match = re.search(r"`([^`]+)` is too complex \((\d+) > (\d+)\)", diag["message"])
        assert match, diag["message"]
        rel = Path(diag["filename"]).resolve().relative_to(root).as_posix()
        key = f"{rel}::{match.group(1)}"
        complexity = int(match.group(2))
        counts[key] += 1
        maxima[key] = max(maxima.get(key, 0), complexity)
    return counts, maxima


def current_complexity_violations(root=ROOT):
    """Count C901 violations by ``file::function`` key from the working tree."""
    ruff = _ruff_command()
    if ruff is None:
        pytest.skip("ruff is not installed in this environment")
    proc = subprocess.run(
        ruff + ["check", "--isolated", "--select", "C901", "--output-format", "json", "."],
        cwd=root, capture_output=True, text=True,
    )
    return _parse_diagnostics(proc, root)


def evaluate_complexity_ratchet(current_counts, current_maxima, baseline_functions):
    """Compare current C901 multiplicity/complexity against the baseline.

    Returns ``(violations, stale)``:

    - violation: current count exceeds the baseline count (a new over-threshold
      function, including a second definition sharing a grandfathered qualified
      name) or current maximum complexity exceeds the baseline maximum;
      reported as sorted ``(key, current_count, allowed_count,
      current_maximum, allowed_maximum)``;
    - stale: current count is below the baseline count; never a failure;
    - equal count with lower or equal maximum complexity is allowed.
    """
    violations = []
    stale = []
    for key in sorted(set(baseline_functions) | set(current_counts)):
        allowed = baseline_functions.get(key, {"count": 0, "max_complexity": 0})
        current_count = current_counts.get(key, 0)
        current_maximum = current_maxima.get(key, 0)
        if (current_count > allowed["count"]
                or current_maximum > allowed["max_complexity"]):
            violations.append((key, current_count, allowed["count"],
                               current_maximum, allowed["max_complexity"]))
        elif current_count < allowed["count"]:
            stale.append(key)
    return violations, stale


def _load_baseline():
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    assert data["schema"] == 1, "unexpected baseline schema"
    assert data["threshold_complexity"] == THRESHOLD, "baseline threshold must match the ratchet"
    functions = data["functions"]
    assert data["violation_count"] == sum(entry["count"] for entry in functions.values()), (
        "baseline violation_count is out of sync with the occurrence counts"
    )
    assert all(entry["count"] >= 1 and entry["max_complexity"] > THRESHOLD
               for entry in functions.values()), (
        "baseline entries must record a positive count and an over-threshold complexity"
    )
    return data


def test_c901_is_owned_by_the_ratchet_not_ruff_config():
    import tomllib

    with RUFF_TOML.open("rb") as handle:
        config = tomllib.load(handle)
    assert "C901" not in config["lint"]["select"], (
        "C901 must stay out of ruff.toml select; tests/test_complexity_ratchet.py "
        "enforces the delta baseline"
    )
    for pattern, rules in config["lint"].get("per-file-ignores", {}).items():
        assert "C901" not in rules, f"C901 per-file ignore must be replaced by the ratchet: {pattern}"


def test_evaluate_rejects_growth_beyond_baseline_complexity():
    baseline = {"a.py::f": {"count": 1, "max_complexity": 12}}
    violations, stale = evaluate_complexity_ratchet(
        {"a.py::f": 1}, {"a.py::f": 14}, baseline)
    assert violations == [("a.py::f", 1, 1, 14, 12)]
    assert stale == []
    violations, stale = evaluate_complexity_ratchet(
        {"a.py::f": 1}, {"a.py::f": 12}, baseline)
    assert violations == [] and stale == []


def test_no_new_or_more_complex_c901_function():
    baseline = _load_baseline()
    current_counts, current_maxima = current_complexity_violations()
    violations, _ = evaluate_complexity_ratchet(current_counts, current_maxima,
                                                baseline["functions"])
    assert not violations, (
        "C901 complexity violations exceed the legacy baseline "
        f"{BASELINE_PATH.name}: "
        + "; ".join(
            f"{key} ({current} definitions, baseline allows {allowed}; "
            f"max {current_max}, baseline allows {allowed_max})"
            for key, current, allowed, current_max, allowed_max in violations
        )
        + ". Split the function under the threshold, or regenerate "
        "tests/complexity_ratchet_baseline.json from committed bytes with reviewed approval."
    )


def _git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def _commit_fixture(root, fixture, blocks, message):
    fixture.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    _git(root, "add", "fixture.py")
    _git(root, "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.invalid",
         "commit", "-qm", message)
    return _git(root, "rev-parse", "HEAD")


def test_ratchet_end_to_end_committed_bytes_boundaries_and_multiplicity(tmp_path):
    ruff = _ruff_command()
    if ruff is None:
        pytest.skip("ruff is not installed in this environment")

    _git(tmp_path, "init", "-q")
    fixture = tmp_path / "fixture.py"
    baseline_rev = _commit_fixture(tmp_path, fixture, [COMPLEX_SOURCE], "baseline")
    baseline_counts, baseline_maxima = _parse_diagnostics(subprocess.run(
        ruff + ["check", "--isolated", "--select", "C901", "--output-format", "json", "."],
        cwd=tmp_path, capture_output=True, text=True,
    ), tmp_path)
    baseline_functions = {
        key: {"count": count, "max_complexity": baseline_maxima[key]}
        for key, count in baseline_counts.items()
    }

    candidate_rev = _commit_fixture(tmp_path, fixture, [
        COMPLEX_SOURCE,          # duplicate qualified name: count grows
        COMPLEX_SOURCE,
        COMPLEX_SOURCE.replace("def complicated(", "def grown_complex("),
    ], "candidate")
    current_counts, current_maxima = _parse_diagnostics(subprocess.run(
        ruff + ["check", "--isolated", "--select", "C901", "--output-format", "json", "."],
        cwd=tmp_path, capture_output=True, text=True,
    ), tmp_path)

    violations, stale = evaluate_complexity_ratchet(current_counts, current_maxima,
                                                    baseline_functions)
    violation_keys = {key for key, *_ in violations}
    assert ("fixture.py::complicated", 2, 1, 14, 14) in violations
    assert ("fixture.py::grown_complex", 1, 0, 14, 0) in violations
    assert violation_keys == {"fixture.py::complicated", "fixture.py::grown_complex"}
    assert stale == []
    assert candidate_rev and baseline_rev
