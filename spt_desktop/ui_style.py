"""Developer Qt stylesheets, embedded as constants in frozen builds."""

import atexit
import importlib
import re
import shutil
import sys
import tempfile
from functools import cache
from pathlib import Path

DEFAULT_THEME = 'light'
_THEME_FILES = {'light': 'light_blue.xml', 'dark': 'dark_blue.xml'}
_UI_DIRECTORY = Path(__file__).resolve().parents[1] / 'resources' / 'ui'
_THEME_DIRECTORY = _UI_DIRECTORY / 'themes'
_ICON_PARENT: Path | None = None


def load_workspace_styles(directory: Path = _UI_DIRECTORY) -> tuple[str, str]:
    if getattr(sys, 'frozen', False):
        from ._ui_style_generated import WORKSPACE, WORKSPACE_COMPACT

        return WORKSPACE, WORKSPACE_COMPACT

    return (
        (directory / 'workspace.qss').read_text(encoding='utf-8'),
        (directory / 'workspace-compact.qss').read_text(encoding='utf-8'),
    )


def _skip_header_whitespace(stylesheet: str, position: int) -> int:
    while position < len(stylesheet) and stylesheet[position].isspace():
        position += 1
    return position


def _read_base_header(stylesheet: str) -> tuple[str, int] | None:
    """Parse the leading base header and return its normalized value and end."""
    position = _skip_header_whitespace(stylesheet, 0)
    if not stylesheet.startswith('/*', position):
        return None
    position += 2

    position = _skip_header_whitespace(stylesheet, position)
    if stylesheet[position:position + 4].casefold() != 'base':
        return None
    position += 4

    position = _skip_header_whitespace(stylesheet, position)
    if not stylesheet.startswith(':', position):
        return None
    position += 1

    value_start = _skip_header_whitespace(stylesheet, position)
    closing_star = stylesheet.find('*', value_start)
    if closing_star < 0 or not stylesheet.startswith('/', closing_star + 1):
        return None

    base = stylesheet[value_start:closing_star].strip().lower()
    return base, closing_star + 2


def discover_themes(directory: Path) -> dict[str, tuple[str, str]]:
    """Read developer QSS files as stable IDs mapped to (base, stylesheet)."""
    themes = {}
    for path in sorted(directory.glob('*.qss')):
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*\.qss', path.name):
            raise ValueError(f'{path.name}: invalid theme filename; use lowercase words separated by hyphens')
        stylesheet = path.read_text(encoding='utf-8-sig')
        header = _read_base_header(stylesheet)
        base = header[0] if header else DEFAULT_THEME
        if base not in _THEME_FILES:
            raise ValueError(f'{path.name}: base must be light or dark')
        if header:
            stylesheet = stylesheet[header[1]:]
        themes[path.stem] = base, stylesheet.strip()
    for base in _THEME_FILES:
        if themes.get(base, (None, ''))[0] != base:
            raise ValueError(f'{base}.qss must define the {base} base theme')
    return themes


@cache
def load_themes() -> dict[str, tuple[str, str]]:
    if getattr(sys, 'frozen', False):
        from ._ui_style_generated import THEMES

        return THEMES
    return discover_themes(_THEME_DIRECTORY)


def is_available_theme(value: object) -> bool:
    return isinstance(value, str) and value in load_themes()


def resolve_theme(theme: str) -> tuple[str, str]:
    themes = load_themes()
    base, stylesheet = themes[theme]
    if theme != base:
        stylesheet = '\n'.join(filter(None, (themes[base][1], stylesheet)))
    return base, stylesheet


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

    base, overlay = resolve_theme(theme)
    extra = {'font_family': f'"{application.font().family()}"', 'density_scale': '0'}
    if base == DEFAULT_THEME:
        extra['primaryColor'] = '#0b66b4'
    else:
        extra.update(primaryColor='#83b9ff', primaryLightColor='#244e7c')
    icon_dir = str(Path(_process_icon_parent()) / base)
    palette = application.palette()
    icon_paths = QDir.searchPaths('icon')
    try:
        stylesheet = build_stylesheet(
            theme=_package_theme_path(base), extra=extra, parent=icon_dir, export=True,
        )
    finally:
        # qt-material updates the application palette and shared prefix while building.
        application.setPalette(palette)
        QDir.setSearchPaths('icon', icon_paths)
    if stylesheet is None:
        raise OSError('Bundled Qt theme unavailable')
    # Qt caches stylesheet pixmaps by URL; each palette needs its own icon prefix.
    icon_prefix = f'sptmaterial{base}'
    QDir.setSearchPaths(icon_prefix, [icon_dir])
    stylesheet = stylesheet.replace('icon:/', f'{icon_prefix}:/')
    material = _strip_universal_font_size(_strip_fixed_heights_and_transforms(stylesheet))
    return '\n'.join(filter(None, (material, overlay)))


def apply_theme(application, theme: str = DEFAULT_THEME) -> None:
    """Install the selected bundled theme at startup."""
    stylesheet = build_theme_stylesheet(application, theme)
    application.setStyle('Fusion')
    application.setStyleSheet(stylesheet)
