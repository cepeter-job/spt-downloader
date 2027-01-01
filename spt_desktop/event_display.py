"""Render checked desktop event messages through the UI copy catalog."""

from .event_messages import message_presentation
from .ui_copy import copy_text, format_text
from .ui_text_schema import DISPLAY_PARAMETERS


def event_display_message(event, operation):
    """Resolve a reviewed event code as presentation only, never as status."""
    if 'message_code' not in event:
        return event.get('message', '')  # legacy event compatibility
    key, values = message_presentation(event, operation)
    if key in DISPLAY_PARAMETERS:
        return format_text(key, **values)
    return copy_text(key, **values)
