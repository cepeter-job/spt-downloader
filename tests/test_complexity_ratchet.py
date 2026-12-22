"""Complexity ratchet: block new or more complex C901 violations.

Ruff C901 is deliberately not selected in ``ruff.toml`` and no per-file C901
ignores remain. The 427 baseline violations at ``a99e94b`` are grandfathered in
``tests/complexity_ratchet_baseline.json``; this test re-runs Ruff with
``--isolated --select C901``, the explicit threshold and ``--ignore-noqa`` and
fails only on delta: a new over-threshold function, a second definition sharing
a grandfathered qualified name, or a higher complexity than the baseline
maximum. Keys use the lexical AST-qualified name (for example
``file::Class.method`` or ``file::outer.inner``), so same-named methods in
different scopes keep separate ceilings. Growth of source length inside an
existing definition is allowed only while its complexity stays at or below the
baseline maximum; a higher complexity is a violation unless the baseline is
regenerated with reviewed approval.

The gate contract and regeneration procedure live in
``docs/contracts/verification.md``.
"""
import ast
from collections import Counter
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUFF_TOML = ROOT / "ruff.toml"
BASELINE_PATH = ROOT / "tests" / "complexity_ratchet_baseline.json"
REQUIREMENTS_PATH = ROOT / "requirements-test.txt"
THRESHOLD = 10


def _pinned_ruff_version():
    pins = [line.split("==", 1)[1].strip()
            for line in REQUIREMENTS_PATH.read_text(encoding="utf-8").splitlines()
            if line.startswith("ruff==")]
    assert len(pins) == 1 and pins[0], "requirements-test.txt must pin exactly one Ruff version"
    return pins[0]


PINNED_RUFF_VERSION = _pinned_ruff_version()
RUFF_SCAN_OPTIONS = (
    "check", "--isolated", "--select", "C901",
    "--config", f"lint.mccabe.max-complexity={THRESHOLD}",
    "--ignore-noqa", "--output-format", "json", ".",
)


def _ruff_version(command):
    try:
        proc = subprocess.run(command + ["--version"], capture_output=True, text=True)
    except OSError:
        return None
    match = re.fullmatch(r"ruff (\S+)\s*", proc.stdout or "") if proc.returncode == 0 else None
    return match.group(1) if match else None


def _ruff_command():
    candidates = []
    exe = shutil.which("ruff")
    if exe:
        candidates.append([exe])
    candidates.append([sys.executable, "-m", "ruff"])
    found = []
    for command in candidates:
        version = _ruff_version(command)
        if version is not None:
            found.append(version)
        if version == PINNED_RUFF_VERSION:
            return command
    raise AssertionError(
        f"Ruff {PINNED_RUFF_VERSION} is required (requirements-test.txt); "
        f"found: {', '.join(sorted(set(found))) or 'none'}"
    )


def _run_ruff(root, ruff):
    return subprocess.run(
        ruff + list(RUFF_SCAN_OPTIONS), cwd=root,
        capture_output=True, text=True, encoding="utf-8",
    )


def _definition_names(root, rel, cache):
    if rel in cache:
        return cache[rel]
    source = (root / rel).read_text(encoding="utf-8")
    lines = source.splitlines()
    names = {}

    class Scan(ast.NodeVisitor):
        def __init__(self):
            self.scope = []

        def visit_ClassDef(self, node):
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        def _visit_function(self, node):
            line = lines[node.lineno - 1]
            header = re.match(r"(?:async\s+)?def\s+", line[node.col_offset:])
            if header is None:
                raise AssertionError(f"cannot locate definition name: {rel}:{node.lineno}")
            column = node.col_offset + header.end() + 1
            names[(node.lineno, column)] = ".".join([*self.scope, node.name])
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        visit_FunctionDef = _visit_function
        visit_AsyncFunctionDef = _visit_function

    Scan().visit(ast.parse(source, filename=rel))
    cache[rel] = names
    return names


def _decode_diagnostics(proc):
    if proc.returncode not in (0, 1):
        raise AssertionError(f"ruff failed with rc={proc.returncode}: {proc.stderr[-400:]}")
    stdout = (proc.stdout or "").strip()
    if not stdout:
        raise AssertionError(
            f"ruff produced no JSON: rc={proc.returncode} stderr={proc.stderr[-400:]}"
        )
    try:
        diagnostics = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise AssertionError(
            f"ruff produced invalid JSON: rc={proc.returncode} stderr={proc.stderr[-400:]}"
        ) from error
    if not isinstance(diagnostics, list):
        raise AssertionError("ruff JSON report must be a list")
    if proc.returncode == 0 and diagnostics:
        raise AssertionError("ruff returned rc=0 with diagnostics")
    if proc.returncode == 1 and not diagnostics:
        raise AssertionError("ruff returned rc=1 without diagnostics")
    return diagnostics


def _diagnostic_entry(diag, root, cache):
    if not isinstance(diag, dict) or diag.get("code") != "C901":
        raise AssertionError(f"unexpected non-C901 ruff diagnostic: {diag!r}")
    message = diag.get("message")
    match = (re.fullmatch(r"`([^`]+)` is too complex \((\d+) > (\d+)\)", message)
             if isinstance(message, str) else None)
    if match is None:
        raise AssertionError(f"unexpected C901 message: {message!r}")
    if int(match.group(3)) != THRESHOLD:
        raise AssertionError(f"ruff C901 threshold {match.group(3)} does not match {THRESHOLD}")
    filename = diag.get("filename")
    if not isinstance(filename, str) or not filename:
        raise AssertionError("ruff diagnostic is missing filename")
    try:
        rel = Path(filename).resolve().relative_to(root).as_posix()
    except ValueError as error:
        raise AssertionError(f"ruff diagnostic path outside root: {filename!r}") from error
    location = diag.get("location")
    if not isinstance(location, dict):
        raise AssertionError("ruff diagnostic is missing location")
    row, column = location.get("row"), location.get("column")
    if type(row) is not int or type(column) is not int:
        raise AssertionError("ruff diagnostic location must have integer row and column")
    qualified = _definition_names(root, rel, cache).get((row, column))
    if qualified is None or qualified.rsplit(".", 1)[-1] != match.group(1):
        raise AssertionError(
            f"ruff C901 diagnostic does not match an AST definition: {rel}:{row}:{column}"
        )
    return f"{rel}::{qualified}", int(match.group(2))


def _parse_diagnostics(proc, root):
    diagnostics = _decode_diagnostics(proc)
    root = Path(root).resolve()
    cache = {}
    counts = Counter()
    maxima = {}
    for diag in diagnostics:
        key, complexity = _diagnostic_entry(diag, root, cache)
        counts[key] += 1
        maxima[key] = max(maxima.get(key, 0), complexity)
    if sum(counts.values()) != len(diagnostics):
        raise AssertionError("C901 diagnostic count mismatch")
    return counts, maxima


def current_complexity_violations(root=ROOT):
    """Count C901 violations by ``file::qualified-name`` key from the working tree."""
    ruff = _ruff_command()
    return _parse_diagnostics(_run_ruff(root, ruff), root)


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
    assert data["schema"] == 2, "unexpected baseline schema"
    assert re.fullmatch(r"[0-9a-f]{40}", data.get("baseline_revision", "")), (
        "baseline_revision must record the measured commit"
    )
    assert data["threshold_complexity"] == THRESHOLD, "baseline threshold must match the ratchet"
    assert data.get("ruff_version") == PINNED_RUFF_VERSION, "baseline Ruff version must match the pin"
    functions = data["functions"]
    assert data["violation_count"] == sum(entry["count"] for entry in functions.values()), (
        "baseline violation_count is out of sync with the occurrence counts"
    )
    assert all(entry["count"] >= 1 and entry["max_complexity"] > THRESHOLD
               for entry in functions.values()), (
        "baseline entries must record a positive count and an over-threshold complexity"
    )
    return data


def _complex_source(name, branches=12, *, indent="", async_=False, noqa=False):
    header = f"{indent}{'async ' if async_ else ''}def {name}(xs):"
    if noqa:
        header += "  # noqa: C901"
    lines = [header, f"{indent}    total = 0", f"{indent}    for x in xs:"]
    for index in range(1, branches + 1):
        lines += [f"{indent}        if x == {index}:", f"{indent}            total += {index}"]
    lines.append(f"{indent}    return total")
    return "\n".join(lines)


def _class_source(name, method, branches):
    return f"class {name}:\n{_complex_source(method, branches, indent='    ')}"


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


def test_ruff_scan_command_pins_threshold_and_ignores_noqa():
    assert f"lint.mccabe.max-complexity={THRESHOLD}" in RUFF_SCAN_OPTIONS
    assert "--ignore-noqa" in RUFF_SCAN_OPTIONS


def test_ruff_missing_or_unpinned_fails_closed(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 1, "", "missing"),
    )
    with pytest.raises(AssertionError, match="required"):
        _ruff_command()
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, "ruff 0.0.0\n", ""),
    )
    with pytest.raises(AssertionError, match="required"):
        _ruff_command()


@pytest.mark.parametrize("returncode,stdout", [
    (0, ""),
    (1, ""),
    (0, "not json"),
    (0, "{}"),
    (1, "[]"),
    (0, '[{"code":"C901"}]'),
    (1, '[{"code":"E501","message":"x"}]'),
    (1, '[{"code":"C901","message":"`f` is too complex (12 > 9)"}]'),
    (1, '[{"code":"C901","message":"unexpected"}]'),
])
def test_parse_diagnostics_fails_closed(returncode, stdout):
    proc = subprocess.CompletedProcess(["ruff"], returncode, stdout, "synthetic stderr")
    with pytest.raises(AssertionError):
        _parse_diagnostics(proc, ROOT)


def test_evaluate_rejects_growth_beyond_baseline_complexity():
    baseline = {"a.py::f": {"count": 1, "max_complexity": 12}}
    violations, stale = evaluate_complexity_ratchet(
        {"a.py::f": 1}, {"a.py::f": 14}, baseline)
    assert violations == [("a.py::f", 1, 1, 14, 12)]
    assert stale == []
    violations, stale = evaluate_complexity_ratchet(
        {"a.py::f": 1}, {"a.py::f": 12}, baseline)
    assert violations == [] and stale == []


def test_evaluate_keeps_separate_ceilings_for_same_bare_name():
    baseline = {
        "a.py::HolderA.receive": {"count": 1, "max_complexity": 12},
        "a.py::HolderB.receive": {"count": 1, "max_complexity": 16},
    }
    violations, stale = evaluate_complexity_ratchet(
        {"a.py::HolderA.receive": 1, "a.py::HolderB.receive": 1},
        {"a.py::HolderA.receive": 14, "a.py::HolderB.receive": 16}, baseline)
    assert violations == [("a.py::HolderA.receive", 1, 1, 14, 12)]
    assert stale == []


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


def _baseline_from_fixture(root, ruff, fixture):
    counts, maxima = _parse_diagnostics(_run_ruff(root, ruff), root)
    return {key: {"count": count, "max_complexity": maxima[key]}
            for key, count in counts.items()}


def test_ratchet_end_to_end_committed_bytes_boundaries_and_multiplicity(tmp_path):
    ruff = _ruff_command()
    _git(tmp_path, "init", "-q")
    fixture = tmp_path / "fixture.py"
    baseline_rev = _commit_fixture(tmp_path, fixture, [
        _complex_source("complicated"),
        _complex_source("grown"),
        _complex_source("fixed"),
        _complex_source("exact10", branches=8),
        _class_source("HolderA", "shared", branches=10),
        _class_source("HolderB", "shared", branches=14),
        _class_source("Original", "moved", branches=12),
    ], "baseline")
    baseline_functions = _baseline_from_fixture(tmp_path, ruff, fixture)

    candidate_rev = _commit_fixture(tmp_path, fixture, [
        _complex_source("complicated"),
        _complex_source("complicated"),                    # duplicate qualified name
        _complex_source("grown", branches=13),            # complexity growth
        _complex_source("fixed", branches=8),             # shrunk: stale, allowed
        _complex_source("exact10", branches=8),           # exact threshold stays clean
        _complex_source("new_complex"),                   # new sync function
        _complex_source("hidden_noqa", noqa=True),        # inline noqa cannot hide it
        _complex_source("async_complex", async_=True),    # new async function
        _class_source("HolderA", "shared", branches=12),  # lower member grows past its own max
        _class_source("HolderB", "shared", branches=14),
        _class_source("Replacement", "moved", branches=12),  # same bare name, new scope
    ], "candidate")
    current_counts, current_maxima = _parse_diagnostics(_run_ruff(tmp_path, ruff), tmp_path)

    violations, stale = evaluate_complexity_ratchet(current_counts, current_maxima,
                                                    baseline_functions)
    violation_keys = {key for key, *_ in violations}
    assert ("fixture.py::complicated", 2, 1, 14, 14) in violations
    assert ("fixture.py::HolderA.shared", 1, 1, 14, 12) in violations
    assert ("fixture.py::Replacement.moved", 1, 0, 14, 0) in violations
    assert ("fixture.py::hidden_noqa", 1, 0, 14, 0) in violations
    assert violation_keys == {
        "fixture.py::complicated", "fixture.py::grown", "fixture.py::new_complex",
        "fixture.py::hidden_noqa", "fixture.py::async_complex",
        "fixture.py::HolderA.shared", "fixture.py::Replacement.moved",
    }
    assert stale == ["fixture.py::Original.moved", "fixture.py::fixed"]
    assert candidate_rev and baseline_rev
