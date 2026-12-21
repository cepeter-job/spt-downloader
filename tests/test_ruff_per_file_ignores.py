"""Hosted regression for root-anchored C901 per-file ignores.

Root-module entries in ruff.toml must be repository-relative identities
(``./coretax.py``), not bare basenames. Ruff matches a basename-only
per-file-ignore pattern in every directory, so a bare ``"coretax.py"`` would
also exempt a future nested ``spt_desktop/coretax.py``. These tests guard the
anchoring statically and prove the root-vs-nested distinction with a synthetic
tree run through the real ruff config. The subprocess case skips when ruff is
not installed; CI's pinned-ruff/test venv provides it.
"""
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUFF_TOML = ROOT / "ruff.toml"

# McCabe complexity 14 (> 10) with no imports, so only C901 is relevant.
COMPLEX_SOURCE = '''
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


def _per_file_ignores():
    with RUFF_TOML.open("rb") as handle:
        config = tomllib.load(handle)
    return config["lint"]["per-file-ignores"]


def test_root_c901_ignores_are_path_anchored():
    bare = []
    for pattern, rules in _per_file_ignores().items():
        if "C901" not in rules:
            continue
        # Anchored when root-relative ("./coretax.py") or a path with a
        # separator ("spt_desktop/app.py"). A bare "coretax.py" is a basename
        # glob that ruff matches in any directory.
        if not (pattern.startswith("./") or "/" in pattern):
            bare.append(pattern)
    assert bare == [], f"bare basename C901 globs match nested same-named files: {bare}"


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


def test_root_legacy_file_exempt_but_nested_same_name_fails(tmp_path):
    ruff = _ruff_command()
    if ruff is None:
        pytest.skip("ruff is not installed in this environment")

    shutil.copyfile(RUFF_TOML, tmp_path / "ruff.toml")
    (tmp_path / "coretax.py").write_text(COMPLEX_SOURCE, encoding="utf-8")
    nested_dir = tmp_path / "spt_desktop"
    nested_dir.mkdir()
    (nested_dir / "coretax.py").write_text(COMPLEX_SOURCE, encoding="utf-8")

    proc = subprocess.run(
        ruff + ["check", ".", "--select", "C901", "--output-format", "json"],
        cwd=tmp_path, capture_output=True, text=True)
    try:
        diagnostics = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        pytest.fail(f"ruff produced no JSON: rc={proc.returncode} stderr={proc.stderr[-400:]}")

    flagged = []
    for diag in diagnostics:
        if diag.get("code") != "C901":
            continue
        name = Path(diag.get("filename", "")).as_posix()
        flagged.append(name.replace(tmp_path.as_posix() + "/", ""))

    root_hits = [f for f in flagged if f.endswith("coretax.py") and "spt_desktop" not in f]
    nested_hits = [f for f in flagged if "spt_desktop/coretax.py" in f]
    assert root_hits == [], f"root legacy coretax.py must stay C901-exempt: {flagged}"
    assert nested_hits, (
        "nested new spt_desktop/coretax.py must not inherit the root exemption; "
        f"flagged={flagged}")
