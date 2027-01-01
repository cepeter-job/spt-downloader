"""Length ratchet: block new function/class units longer than 200 lines.

Legacy long units are grandfathered in ``tests/length_ratchet_baseline.json``
and measured from immutable committed git bytes by
``scripts.quality_inventory`` (audit recommendation #4,
``docs/audits/2026-12-21-redundancy-and-structure-audit.md``).

``evaluate_length_ratchet`` is pure; ``inventory`` itself runs Git subprocesses
to read committed bytes. The gate contract and regeneration procedure live in
``docs/contracts/verification.md``.
"""
from collections import Counter
import json
from pathlib import Path
import subprocess

from scripts.quality_inventory import inventory

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "tests" / "length_ratchet_baseline.json"
MAX_LINES = 200


def evaluate_length_ratchet(current_counts, legacy_units):
    """Compare long-unit multiplicity against grandfathered baseline counts.

    ``current_counts`` maps ``file::kind::qualified-name`` to the number of
    currently long definitions with that key, so duplicate qualified names
    (for example conditional implementations) keep their multiplicity.
    ``legacy_units`` is the baseline mapping key -> {"count": int, ...}.
    Returns ``(violations, stale_keys)``:

    - violation: current count exceeds the baseline count (a new long unit,
      including a second long definition sharing a grandfathered qualified
      name); reported as sorted ``(key, current_count, allowed_count)``;
    - stale: current count is below the baseline count (a grandfathered unit
      shrunk, was renamed/removed, or fewer duplicates remain); never a
      failure;
    - line growth of an existing grandfathered definition keeps the same key
      and count and is allowed.
    """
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


def current_long_counts(root=ROOT, revision="HEAD"):
    """Count long units by key from immutable committed git bytes.

    Requires both inventory schema fields; a missing ``classes`` field is a
    hard error rather than a silent set of stale class keys.
    """
    inv = inventory(root, revision)
    functions = inv["functions"]
    classes = inv["classes"]
    counts = Counter()
    for row in functions:
        if row["lines"] > MAX_LINES:
            counts[f"{row['file']}::function::{row['name']}"] += 1
    for row in classes:
        if row["lines"] > MAX_LINES:
            counts[f"{row['file']}::class::{row['name']}"] += 1
    return counts


def _load_baseline():
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    assert data["schema"] == 1, "unexpected baseline schema"
    assert data["threshold_lines"] == MAX_LINES, "baseline threshold must match the ratchet"
    units = data["units"]
    assert data["unit_count"] == sum(entry["count"] for entry in units.values()), (
        "baseline unit_count is out of sync with the occurrence counts"
    )
    assert all(entry["count"] >= 1 and entry["lines"] > MAX_LINES for entry in units.values()), (
        "baseline entries must record a positive count and an over-threshold line count"
    )
    return data


def test_no_new_function_or_class_exceeds_200_lines():
    baseline = _load_baseline()
    current_counts = current_long_counts()
    violations, _ = evaluate_length_ratchet(current_counts, baseline["units"])
    assert not violations, (
        "Long function/class definition(s) exceed the 200-line threshold beyond "
        f"the legacy baseline {BASELINE_PATH.name}: "
        + "; ".join(
            f"{key} ({current} long definitions, baseline allows {allowed})"
            for key, current, allowed in violations
        )
        + ". Split the unit under 200 lines, or regenerate "
        "tests/length_ratchet_baseline.json from committed bytes with reviewed approval."
    )


def _function_source(name, total_lines, *, async_=False, indent=""):
    header = f"{indent}{'async ' if async_ else ''}def {name}():\n"
    body = "".join(f"{indent}    value = 1\n" for _ in range(total_lines - 1))
    return header + body


def _class_source(name, total_lines):
    header = f"class {name}:\n"
    body = "".join("    value = 1\n" for _ in range(total_lines - 1))
    return header + body


def _class_with_method(class_name, method_name, method_lines):
    return f"class {class_name}:\n" + _function_source(method_name, method_lines, indent="    ")


def _git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def _commit_fixture(root, fixture, blocks, message):
    fixture.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    _git(root, "add", "fixture.py")
    _git(root, "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.invalid",
         "commit", "-qm", message)
    return _git(root, "rev-parse", "HEAD")


def test_ratchet_end_to_end_committed_bytes_boundaries_classes_and_multiplicity(tmp_path):
    _git(tmp_path, "init", "-q")
    fixture = tmp_path / "fixture.py"
    baseline_rev = _commit_fixture(tmp_path, fixture, [
        _function_source("exact200", 200),      # 200 lines: not long
        _function_source("legacy_long", 201),
        _function_source("grown_long", 201),
        _function_source("fixed_long", 201),
        _class_source("LegacyClass", 201),
    ], "baseline")
    baseline_counts = current_long_counts(tmp_path, baseline_rev)
    legacy_units = {key: {"count": count} for key, count in baseline_counts.items()}

    candidate_rev = _commit_fixture(tmp_path, fixture, [
        _function_source("exact200", 200),                 # boundary stays clean
        _function_source("exact201", 201),                 # new long sync function
        _function_source("async_long", 201, async_=True),  # new long async function
        _function_source("legacy_long", 201),              # duplicate qualified name
        _function_source("legacy_long", 201),              # second long definition
        _function_source("grown_long", 260),               # growth: same key/count
        _function_source("fixed_long", 50),                # shrunk: stale, allowed
        _class_source("LegacyClass", 201),                 # grandfathered class
        _class_source("LongClass", 201),                   # new long class
        _class_with_method("Holder", "long_method", 201),  # long class + nested long method
    ], "candidate")
    current_counts = current_long_counts(tmp_path, candidate_rev)
    assert current_long_counts(tmp_path, "HEAD^") == baseline_counts

    violations, stale = evaluate_length_ratchet(current_counts, legacy_units)
    violation_keys = {key for key, _current, _allowed in violations}
    assert "fixture.py::function::exact200" not in current_counts
    assert violation_keys == {
        "fixture.py::function::exact201",
        "fixture.py::function::async_long",
        "fixture.py::function::legacy_long",
        "fixture.py::class::LongClass",
        "fixture.py::class::Holder",
        "fixture.py::function::Holder.long_method",
    }
    assert ("fixture.py::function::legacy_long", 2, 1) in violations
    assert stale == ["fixture.py::function::fixed_long"]
    assert "fixture.py::function::grown_long" not in violation_keys
    assert "fixture.py::class::LegacyClass" not in violation_keys


def test_inventory_passes_revision_after_git_option_terminator(monkeypatch, tmp_path):
    commit = "a" * 40
    commands = []

    def git_command(args, *, cwd, text=False):
        assert cwd == tmp_path
        commands.append(args)
        return commit + "\n" if text else b""

    monkeypatch.setattr(subprocess, "check_output", git_command)

    assert inventory(tmp_path, "HEAD^")["revision"] == commit
    assert commands == [
        ["git", "rev-parse", "--verify", "--end-of-options", "HEAD^^{commit}"],
        ["git", "ls-tree", "-r", "-z", "--name-only", commit],
    ]


def test_refactored_units_avoid_statement_packing():
    """Split units keep one statement per line instead of semicolon packing."""
    import tokenize
    units = (
        "coretax_badan_template.py", "coretax_browser.py", "coretax_corporate.py",
        "coretax_exporter.py", "coretax_json.py", "coretax_json_capture.py",
        "coretax_mpn.py", "coretax_mpn_browser.py", "spt_gui.py",
        "spt_desktop/app.py", "spt_desktop/controller.py", "spt_desktop/job_pruning.py",
    )
    packed = []
    for name in units:
        with (ROOT / name).open("rb") as stream:
            for token in tokenize.tokenize(stream.readline):
                if token.type == tokenize.OP and token.string == ";":
                    packed.append(f"{name}:{token.start[0]}")
    assert not packed, "statement packing with semicolons: " + ", ".join(packed)
