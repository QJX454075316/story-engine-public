"""Agent protocol definitions shared across transports (v7.4 P7)."""

from .events import (
    EVENT_SPECS,
    VALID_EVENT_TYPES,
    EventSpec,
    is_known,
    is_user_visible,
    ui_location,
)

__all__ = [
    "EVENT_SPECS",
    "VALID_EVENT_TYPES",
    "EventSpec",
    "is_known",
    "is_user_visible",
    "ui_location",
]
