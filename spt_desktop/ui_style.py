"""Developer Qt stylesheets, embedded as constants in frozen builds."""

import importlib
import re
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


def _strip_universal_font_size(stylesheet: str) -> str:
    """Drop the ``* { ... }`` pixel size so widget point sizes keep meaning.

    qt-material pins every widget to one pixel size, which would override the
    12-point bug-report contact font and the relative heading sizes the Qt
    view owns. Only the universal block loses its size; themed per-widget
    sizes elsewhere in the stylesheet stay.
    """
    start = stylesheet.index('* {')
    end = stylesheet.index('}', start)
    block = stylesheet[start:end]
    stripped = re.sub(r'\s*font-size:[^;]+;', '', block, count=1)
    return stylesheet[:start] + stripped + stylesheet[end:]


def apply_theme(application) -> None:
    """Apply the qt-material light theme with the brand blue primary.

    The import is lazy and ordered: qt_material resolves its Qt bindings from
    ``sys.modules``, so PySide6 must be imported first.
    """
    importlib.import_module('PySide6.QtWidgets')
    from qt_material import build_stylesheet

    application.setStyle('Fusion')
    stylesheet = build_stylesheet(
        theme='light_blue.xml',
        extra={
            'primaryColor': '#0b66b4',
            'font_family': f'"{application.font().family()}"',
            'density_scale': '0',
        },
    )
    application.setStyleSheet(_strip_universal_font_size(stylesheet))
