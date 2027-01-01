"""Developer Qt stylesheets, embedded as constants in frozen builds."""

import atexit
import importlib
import re
import shutil
import sys
import tempfile
from pathlib import Path

DEFAULT_THEME = 'light'
_THEME_FILES = {'light': 'light_blue.xml', 'dark': 'dark_blue.xml'}
THEME_CHOICES = tuple(_THEME_FILES)
_ICON_PARENT: Path | None = None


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
    declaration = block.find('font-size:')
    if declaration != -1:
        semicolon = block.find(';', declaration)
        if semicolon != -1:
            leading = declaration
            while leading > 0 and block[leading - 1].isspace():
                leading -= 1
            block = block[:leading] + block[semicolon + 1:]
    return stylesheet[:start] + block + stylesheet[end:]


def _strip_fixed_heights_and_transforms(stylesheet: str) -> str:
    """Restore natural control sizing and literal label rendering.

    qt-material pins a fixed pixel height on nearly every control and renders
    button labels uppercase. The workspace layout contracts own control
    metrics, and ``resources/ui/id-ID.xml`` owns presentation copy, so every
    positive fixed height and every text transform comes out of the rendered
    stylesheet. Padding, colors and borders keep the Material look.
    """
    stylesheet = re.sub(r'\n\s*height:\s*[1-9]\d*px;', '', stylesheet)
    stylesheet = re.sub(r'\n\s*text-transform:\s*\w+;', '', stylesheet)
    return stylesheet


def _package_theme_path(theme: str) -> str:
    """Absolute path to the selected bundled theme.

    qt-material's ``get_theme`` resolves a bare theme name against the current
    working directory before the package directory, so a same-named file in
    the launch directory would replace the bundled theme. The absolute package
    path keeps the bundled theme authoritative in source and frozen runs.
    """
    module = importlib.import_module('qt_material')
    return str(Path(module.__file__).resolve().parent / 'themes' / _THEME_FILES[theme])


def _process_icon_parent() -> str:
    """Fresh per-process directory for generated theme icons.

    qt-material's default parent is ``~/.qt_material/theme``, shared across
    applications; its generator removes and recreates that directory, so a
    second launch or the self-test beside a running app could replace the
    other process's icons. Each process owns this directory, keeps it for the
    GUI lifetime (the QDir icon search path points at it) and removes it at
    interpreter exit.
    """
    global _ICON_PARENT
    if _ICON_PARENT is None:
        _ICON_PARENT = Path(tempfile.mkdtemp(prefix='spt-qt-material-icons-'))
        atexit.register(shutil.rmtree, _ICON_PARENT, ignore_errors=True)
    return str(_ICON_PARENT)


def build_theme_stylesheet(application, theme: str) -> str:
    """Prepare a bundled theme without changing the visible stylesheet.

    The import is lazy and ordered: qt_material resolves its Qt bindings from
    ``sys.modules``, so PySide6 must be imported first.
    """
    from PySide6.QtCore import QDir
    from qt_material import build_stylesheet

    extra = {'font_family': f'"{application.font().family()}"', 'density_scale': '0'}
    if theme == DEFAULT_THEME:
        extra['primaryColor'] = '#0b66b4'
    else:
        extra.update(primaryColor='#83b9ff', primaryLightColor='#244e7c')
    icon_dir = str(Path(_process_icon_parent()) / theme)
    palette = application.palette()
    icon_paths = QDir.searchPaths('icon')
    try:
        stylesheet = build_stylesheet(
            theme=_package_theme_path(theme), extra=extra, parent=icon_dir, export=True,
        )
    finally:
        # qt-material updates the application palette and shared prefix while building.
        application.setPalette(palette)
        QDir.setSearchPaths('icon', icon_paths)
    if stylesheet is None:
        raise OSError('Bundled Qt theme unavailable')
    # Qt caches stylesheet pixmaps by URL; each palette needs its own icon prefix.
    icon_prefix = f'sptmaterial{theme}'
    QDir.setSearchPaths(icon_prefix, [icon_dir])
    stylesheet = stylesheet.replace('icon:/', f'{icon_prefix}:/')
    if theme == 'dark':
        stylesheet += """
QTableView::item:selected:focus, QTreeView::item:selected:focus, QListView::item:selected:focus {
    color: #0b1120; selection-color: #0b1120;
}
"""
    return _strip_universal_font_size(_strip_fixed_heights_and_transforms(stylesheet))


def apply_theme(application, theme: str = DEFAULT_THEME) -> None:
    """Install the selected bundled theme at startup."""
    stylesheet = build_theme_stylesheet(application, theme)
    application.setStyle('Fusion')
    application.setStyleSheet(stylesheet)
