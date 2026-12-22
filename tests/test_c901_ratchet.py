"""C901 ratchet: block new Ruff McCabe complexity violations beyond baseline."""
import json
import subprocess

from scripts.c901_ratchet import (
    BASELINE_PATH,
    MAX_COMPLEXITY,
    current_c901_counts,
    evaluate_c901_ratchet,
    measure_c901,
)


def _load_baseline():
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    assert data["schema"] == 1, "unexpected baseline schema"
    assert data["threshold_complexity"] == MAX_COMPLEXITY, "baseline threshold must match the ratchet"
    violations = data["violations"]
    assert data["violation_count"] == sum(entry["count"] for entry in violations.values()), (
        "baseline violation_count is out of sync with the occurrence counts"
    )
    assert all(entry["count"] >= 1 and entry["complexity"] > MAX_COMPLEXITY
               for entry in violations.values()), (
        "baseline entries must record a positive count and an over-threshold complexity"
    )
    return data


def test_no_new_c901_violations_beyond_baseline():
    baseline = _load_baseline()
    current_counts = current_c901_counts()
    violations, _ = evaluate_c901_ratchet(current_counts, baseline["violations"])
    assert not violations, (
        "C901 complexity violation(s) exceed the legacy baseline "
        f"{BASELINE_PATH.name}: "
        + "; ".join(
            f"{key} ({current} violations, baseline allows {allowed})"
            for key, current, allowed in violations
        )
        + ". Reduce complexity, or regenerate tests/c901_ratchet_baseline.json "
        "from committed bytes with reviewed approval."
    )


def _complex_source(name, branches):
    lines = [f"def {name}(value):", "    result = 0"]
    for index in range(branches):
        lines.extend([f"    if value == {index}:", f"        result += {index}"])
    lines.append("    return result")
    return "\n".join(lines) + "\n"


def _git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def _commit_fixture(root, fixture, source, message):
    fixture.write_text(source, encoding="utf-8")
    _git(root, "add", "fixture.py")
    _git(root, "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.invalid",
         "commit", "-qm", message)
    return _git(root, "rev-parse", "HEAD")


def test_c901_ratchet_measures_committed_bytes_counts_multiplicity_and_delta(tmp_path):
    _git(tmp_path, "init", "-q")
    fixture = tmp_path / "fixture.py"
    baseline_source = "\n".join([
        _complex_source("legacy", 10),   # complexity 11: violation
        _complex_source("legacy", 10),   # duplicate qualified name: second violation
        _complex_source("fixed", 10),    # complexity 11: violation
        _complex_source("exact10", 9),   # complexity 10: clean
    ])
    baseline_rev = _commit_fixture(tmp_path, fixture, baseline_source, "baseline")
    baseline_entries = measure_c901(tmp_path, baseline_rev)
    assert baseline_entries["fixture.py::function::legacy"] == {"count": 2, "complexity": 11}
    assert baseline_entries["fixture.py::function::fixed"] == {"count": 1, "complexity": 11}
    assert "fixture.py::function::exact10" not in baseline_entries

    candidate_source = "\n".join([
        _complex_source("legacy", 10),   # unchanged
        _complex_source("legacy", 13),   # complexity growth: same key/count
        _complex_source("fixed", 9),     # complexity 10: stale, allowed
        _complex_source("exact10", 9),   # unchanged
        _complex_source("new_complex", 10),  # complexity 11: new violation
    ])
    candidate_rev = _commit_fixture(tmp_path, fixture, candidate_source, "candidate")
    fixture.write_text(_complex_source("dirty", 10), encoding="utf-8")
    assert current_c901_counts(tmp_path, baseline_rev) == {
        "fixture.py::function::legacy": 2,
        "fixture.py::function::fixed": 1,
    }
    current_counts = current_c901_counts(tmp_path, candidate_rev)
    violations, stale = evaluate_c901_ratchet(current_counts, baseline_entries)
    assert violations == [("fixture.py::function::new_complex", 1, 0)]
    assert stale == ["fixture.py::function::fixed"]
