"""Agent event protocol (v7.4 P7).

Single source of truth for the stdout JSONL events the Python backend streams to
the Electron/React frontend. Each event declares whether it is user-visible,
whether it should be persisted, and where the UI surfaces it. VALID_EVENT_TYPES
is derived from this table so the adapter and the frontend cannot drift.

Keep in sync with renderer/src/lib/agentEvents.ts (a test locks the shared set).
"""

from dataclasses import dataclass
from typing import Dict

# Where the frontend surfaces an event.
UI_CHAT = "chat"          # a chat/transcript line
UI_STATUS = "status"      # transient status-bar text
UI_PROGRESS = "progress"  # progress indicator (completed/total)
UI_STREAM = "stream"      # incremental chapter draft
UI_RESULT = "result"      # final result panel
UI_HIDDEN = "hidden"      # diagnostics only; not shown to the user

_UI_LOCATIONS = {UI_CHAT, UI_STATUS, UI_PROGRESS, UI_STREAM, UI_RESULT, UI_HIDDEN}


@dataclass(frozen=True)
class EventSpec:
    type: str
    description: str
    user_visible: bool
    persistable: bool
    ui_location: str


def _spec(type_, description, user_visible, persistable, ui_location) -> EventSpec:
    assert ui_location in _UI_LOCATIONS, ui_location
    return EventSpec(type_, description, user_visible, persistable, ui_location)


EVENT_SPECS: Dict[str, EventSpec] = {
    s.type: s for s in [
        _spec("started", "Turn started", True, False, UI_STATUS),
        _spec("status", "Human-readable status message", True, False, UI_STATUS),
        _spec("memory_hits", "Memory search results", True, False, UI_STATUS),
        _spec("goal_analysis", "Goal analysis completed", True, False, UI_STATUS),
        _spec("goal_step", "GoalRunner step transition", True, False, UI_PROGRESS),
        _spec("phase", "SmartLoop phase transition", True, False, UI_STATUS),
        _spec("task_start", "Individual task starting", True, False, UI_PROGRESS),
        _spec("task_complete", "Individual task completed", True, False, UI_PROGRESS),
        _spec("task_error", "Individual task failed", True, True, UI_PROGRESS),
        _spec("progress", "Overall progress (completed/total)", True, False, UI_PROGRESS),
        _spec("token_delta", "Incremental chapter draft text", True, False, UI_STREAM),
        _spec("chapter_quality", "Chapter quality report (score/grade/auto-revision/usage)", True, False, UI_STATUS),
        _spec("provider_switch", "Cross-provider/model fallback occurred", True, True, UI_STATUS),
        _spec("stream_fallback", "Streaming fell back to non-stream", True, True, UI_STATUS),
        _spec("llm_metrics", "LLM call metrics", False, True, UI_HIDDEN),
        _spec("result", "Final result", True, True, UI_RESULT),
        _spec("file_changed", "Workspace file change notification", True, False, UI_STATUS),
        _spec("character_update", "Character roster changed (minor registered / major created / promotion suggested)", True, False, UI_STATUS),
        _spec("cancelled", "Turn cancelled by user", True, False, UI_STATUS),
        _spec("error", "Error event", True, True, UI_CHAT),
        _spec("done", "Turn complete", True, False, UI_STATUS),
        _spec("log", "Diagnostic log line", False, False, UI_HIDDEN),
        _spec("pong", "Heartbeat response", False, False, UI_HIDDEN),
        _spec("api_result", "API command result", False, False, UI_HIDDEN),
    ]
}

VALID_EVENT_TYPES = frozenset(EVENT_SPECS)


def is_known(event_type: str) -> bool:
    return event_type in EVENT_SPECS


def is_user_visible(event_type: str) -> bool:
    spec = EVENT_SPECS.get(event_type)
    return bool(spec and spec.user_visible)


def ui_location(event_type: str) -> str:
    spec = EVENT_SPECS.get(event_type)
    return spec.ui_location if spec else UI_HIDDEN
