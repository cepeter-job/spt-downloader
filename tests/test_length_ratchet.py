"""Length ratchet: block new function/class units longer than 200 lines.

Legacy long units are grandfathered in ``tests/length_ratchet_baseline.json``
and measured from immutable committed git bytes by
``scripts.quality_inventory`` (audit recommendation #4,
``docs/audits/2026-12-21-redundancy-and-structure-audit.md``).
"""
import json
from pathlib import Path

from scripts.quality_inventory import inventory

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "tests" / "length_ratchet_baseline.json"
MAX_LINES = 200


def evaluate_length_ratchet(current_long, legacy_units):
    """Compare current long units against grandfathered baseline keys.

    ``current_long`` maps ``file::kind::qualified-name`` to line count for
    every unit currently over the threshold. ``legacy_units`` is the baseline
    ``units`` mapping. Returns ``(new_keys, stale_keys)``: new keys block;
    stale keys (a grandfathered unit shrunk, was renamed or removed) do not.
    Growth of an already-grandfathered unit is the same key and is allowed,
    matching the whole-unit grandfathering of the C901 per-file baseline.
    """
    legacy = set(legacy_units)
    current = set(current_long)
    return sorted(current - legacy), sorted(legacy - current)


def _current_long_units():
    inv = inventory(ROOT, "HEAD")
    long_units = {}
    for row in inv["functions"]:
        if row["lines"] > MAX_LINES:
            long_units[f"{row['file']}::function::{row['name']}"] = row["lines"]
    for row in inv.get("classes", []):
        if row["lines"] > MAX_LINES:
            long_units[f"{row['file']}::class::{row['name']}"] = row["lines"]
    return long_units


def _load_baseline():
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    assert data["threshold_lines"] == MAX_LINES, "baseline threshold must match the ratchet"
    assert data["unit_count"] == len(data["units"]), "baseline unit_count is out of sync"
    return data


def test_no_new_function_or_class_exceeds_200_lines():
    baseline = _load_baseline()
    current_long = _current_long_units()
    new_keys, _ = evaluate_length_ratchet(current_long, baseline["units"])
    assert not new_keys, (
        "New function/class unit(s) exceed 200 lines and are not in the legacy "
        f"baseline {BASELINE_PATH.name}: "
        + "; ".join(f"{key} ({current_long[key]} lines)" for key in new_keys)
        + ". Split the unit under 200 lines, or regenerate "
        "tests/length_ratchet_baseline.json from committed bytes with reviewed approval."
    )


def test_ratchet_helper_blocks_new_allows_growth_and_stale():
    legacy = {
        "coretax_json_capture.py::class::DetailJsonCapture": 2549,
        "coretax_corporate.py::function::observe_forms": 579,
    }
    # Growth of a grandfathered unit keeps the same key; a brand-new long unit
    # is a new key and must be reported.
    current = {
        "coretax_json_capture.py::class::DetailJsonCapture": 2560,
        "coretax_corporate.py::function::observe_forms": 579,
        "spt_desktop/app.py::function::brand_new_long_dialog": 240,
    }
    new_keys, stale_keys = evaluate_length_ratchet(current, legacy)
    assert new_keys == ["spt_desktop/app.py::function::brand_new_long_dialog"]
    assert stale_keys == []

    # After observe_forms is refactored under threshold it disappears from the
    # current long set: that is a stale baseline key, never a blocking new key.
    current_after_fix = {
        "coretax_json_capture.py::class::DetailJsonCapture": 2560,
    }
    new_after, stale_after = evaluate_length_ratchet(current_after_fix, legacy)
    assert new_after == []
    assert stale_after == ["coretax_corporate.py::function::observe_forms"]
