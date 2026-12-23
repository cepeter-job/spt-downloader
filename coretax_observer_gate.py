"""Shared strict-gate diagnostics for native coverage observers."""
from spt_desktop import diagnostics


def record_gate(event, field, name):
    """Record which strict gate refused native coverage (fixed enum only)."""
    diagnostics.record(event, **{field: name})
    return None
