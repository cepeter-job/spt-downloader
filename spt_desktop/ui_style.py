"""Developer Qt stylesheets, embedded as constants in frozen builds."""

import sys
from pathlib import Path


def load_workspace_styles() -> tuple[str, str]:
    if getattr(sys, 'frozen', False):
        from ._ui_style_generated import WORKSPACE, WORKSPACE_COMPACT

        return WORKSPACE, WORKSPACE_COMPACT

    directory = Path(__file__).resolve().parents[1] / 'resources' / 'ui'
    return (
        (directory / 'workspace.qss').read_text(encoding='utf-8'),
        (directory / 'workspace-compact.qss').read_text(encoding='utf-8'),
    )
