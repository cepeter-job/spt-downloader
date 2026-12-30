"""Approved Indonesian UI copy; developer XML is compiled for frozen builds."""

import sys
from types import MappingProxyType
from typing import Mapping

from .event_messages import message_presentation
from .ui_text_schema import COUNT_PARAMETERS, DISPLAY_PARAMETERS

if getattr(sys, 'frozen', False):
    # PyInstaller bundles generated Python constants, never an external XML file.
    from ._ui_copy_generated import STRINGS as _STRINGS
else:
    # Local source runs immediately reflect developer edits to the repository XML.
    from .ui_text_xml import load_strings
    _STRINGS = load_strings()

COPY: Mapping[str, str] = MappingProxyType(_STRINGS)
_COUNT_PARAMETERS = COUNT_PARAMETERS


def copy_text(key: str, **values: str | int) -> str:
    """Reject broken templates rather than rendering misleading counts."""
    template = COPY[key]
    expected = _COUNT_PARAMETERS.get(key, frozenset())
    if values.keys() != expected:
        raise ValueError('Copy parameters do not match the named template')
    for value in values.values():
        if type(value) is not int:
            raise TypeError('Copy counters must be integers, not booleans or text')
        if value < 0:
            raise ValueError('Copy counters cannot be negative')
    return template.format(**values)


def format_text(key: str, **values: str | int) -> str:
    """Interpolate only reviewed named UI fields, without format directives."""
    template = COPY[key]
    expected = DISPLAY_PARAMETERS[key]
    if values.keys() != expected:
        raise ValueError('Copy parameters do not match the named template')
    if any(type(value) not in (int, str) for value in values.values()):
        raise TypeError('Display values must be strings or integers')
    return template.format(**values)


def event_display_message(event, operation):
    """Resolve a reviewed event code as presentation only, never as status."""
    if 'message_code' not in event:
        return event.get('message', '')  # legacy event compatibility
    key, values = message_presentation(event, operation)
    if key in DISPLAY_PARAMETERS:
        return format_text(key, **values)
    return copy_text(key, **values)
