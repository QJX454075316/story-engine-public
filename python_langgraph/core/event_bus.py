"""
EventBus — V6.0 事件总线.
Publish/subscribe replaces EventExtractor→StateUpdater one-way flow.
"""

from typing import Dict, List, Callable, Any

EVENT_TYPES = ["character_killed","character_promoted","character_betrayed",
    "relationship_changed","conflict_escalated","conflict_resolved",
    "plot_stage_advanced","foreshadow_paid_off","foreshadow_overdue",
    "world_war_started","faction_expanded","technology_advanced",
    "reveal_triggered","volume_climax_reached","chapter_written"]

class EventBus:
    def __init__(self):
        self._subs: Dict[str, List[Callable]] = {t:[] for t in EVENT_TYPES}
        self._history: List[dict] = []

    def subscribe(self, ev_type: str, handler: Callable):
        if ev_type in self._subs: self._subs[ev_type].append(handler)

    def publish(self, ev_type: str, data: dict = None) -> list:
        self._history.append({"type":ev_type,"data":data or {}})
        return [h(data or {}) for h in self._subs.get(ev_type,[])]

    def publish_all(self, events: list) -> list:
        return [r for ev in events for r in self.publish(ev.get("type",""), ev.get("data",{}))]

    def get_history(self, n: int = 20) -> list: return self._history[-n:]

_bus: EventBus = None
def get_event_bus() -> EventBus:
    global _bus
    if _bus is None: _bus = EventBus()
    return _bus
