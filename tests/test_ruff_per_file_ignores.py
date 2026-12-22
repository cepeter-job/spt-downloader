"""Regression: C901 complexity is gated by measured ratchet, not per-file ignores."""
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def test_c901_uses_measured_ratchet_not_per_file_ignores():
    config = tomllib.loads((ROOT / "ruff.toml").read_text(encoding="utf-8"))
    assert "C901" not in config["lint"]["select"]
    ignores = config["lint"].get("per-file-ignores", {})
    assert not any("C901" in rules for rules in ignores.values())
