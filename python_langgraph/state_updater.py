"""
State Updater — applies extracted CharacterEvents to UnifiedCharacterState
and RelationshipMatrix instances, then persists via WorldStateDB.
"""

from typing import Dict, List, Tuple, Any
from dataclasses import dataclass, field
from .core.logger import get_logger as _get_logger
_logger = _get_logger("state_updater")


from .character.event_extractor import CharacterEvent, EventType
from .character.unified_character_state import UnifiedCharacterState
from .character.relationship_matrix import RelationshipMatrix


@dataclass
class StateUpdateResult:
    """Summary of changes applied by a StateUpdater run."""
    chapter_id: int = 0
    events_processed: int = 0
    states_updated: int = 0
    relationships_updated: int = 0
    state_diffs: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> dict:
        return {"chapter_id": self.chapter_id, "events_processed": self.events_processed, "states_updated": self.states_updated, "relationships_updated": self.relationships_updated, "state_diffs": self.state_diffs, "errors": self.errors, "summary": self.summary}


class StateUpdater:
    """Applies CharacterEvent list to character state and relationship state."""

    def __init__(self, world_db=None):
        self._db = world_db

    def apply_chapter_events(self, work_id: str, chapter_id: int, events: List[CharacterEvent], states: Dict[str, UnifiedCharacterState], relationships: Dict[Tuple[str, str], RelationshipMatrix]) -> StateUpdateResult:
        result = StateUpdateResult(chapter_id=chapter_id)
        name_to_id = {s.character_name: s.character_id for s in states.values()}
        id_to_state = {s.character_id: s for s in states.values()}
        for event in events:
            try:
                char_id = event.character_id
                if char_id in name_to_id:
                    char_id = name_to_id[char_id]
                state = id_to_state.get(char_id)
                if not state:
                    continue
                prev = UnifiedCharacterState(character_id=state.character_id, character_name=state.character_name, physical=state.physical.__class__(**state.physical.to_dict()), emotional=state.emotional.__class__(**state.emotional.to_dict()), mental=state.mental.__class__(**state.mental.to_dict()), social=state.social.__class__(**state.social.to_dict()), goals=state.goals.__class__(**state.goals.to_dict()), arc_stage=state.arc_stage)
                state.apply_event(event)
                state.last_updated_chapter = chapter_id
                diff = state.diff(prev)
                if diff:
                    result.state_diffs[state.character_name] = diff
                result.states_updated += 1
                result.events_processed += 1
                if event.event_type == EventType.RELATIONSHIP_CHANGE:
                    for rc in event.relationship_changes:
                        target_name = rc.get("target_name", "")
                        target_id = name_to_id.get(target_name, target_name)
                        key = tuple(sorted([char_id, target_id]))
                        if key in relationships:
                            relationships[key].update_dimension(rc.get("dimension", "trust"), float(rc.get("delta", 0)), rc.get("reason", ""), chapter_id)
                            result.relationships_updated += 1
            except Exception as e:
                result.errors.append(f"{event.character_name}: {e}")
        diffs = [f"{n}: {', '.join(d.keys())}" for n, d in result.state_diffs.items()] if result.state_diffs else []
        result.summary = f"Ch{chapter_id}: {result.events_processed} events → {result.states_updated} states, {result.relationships_updated} relations" + (f" [{', '.join(diffs[:5])}]" if diffs else "")
        if self._db:
            self._persist(work_id, chapter_id, states, relationships, result)
        return result

    def _persist(self, work_id: str, chapter_id: int, states: Dict[str, UnifiedCharacterState], relationships: Dict[Tuple[str, str], RelationshipMatrix], result: StateUpdateResult) -> None:
        try:
            for state in states.values():
                self._db.upsert_character_state_v2(state.to_dict(), work_id=work_id)
            for key, matrix in relationships.items():
                self._db.upsert_relationship_matrix(matrix.to_dict(), work_id=work_id)
            self._db.record_chapter_events(work_id, chapter_id, result.to_dict())
        except Exception as e:
            _logger.error(f"Persist error: {e}")
            result.errors.append(f"persist: {e}")


class StateUpdaterFactory:
    """Creates StateUpdater and pre-loads all state for a chapter write."""

    def __init__(self, work_id: str, world_db=None, behavior_manager=None, relationship_manager=None):
        self.work_id = work_id
        self._db = world_db
        self.behavior_manager = behavior_manager
        self.relationship_manager = relationship_manager
        self.updater = StateUpdater(world_db)

    def prepare_for_chapter(self, characters: list, chapter_id: int):
        """Pre-load all state for chapter write. Returns (states, relationships, behavior_constraints)."""
        from .character.unified_character_state import StateManager
        from .character.relationship_matrix import RelationshipManager
        state_mgr = StateManager(self._db)
        rel_mgr = self.relationship_manager or RelationshipManager(self._db)
        states = {}
        for char in characters:
            name = char.static.name if hasattr(char, 'static') else char.name
            char_id = getattr(char, 'id', '') or name
            states[char_id] = state_mgr.get_or_create(char, chapter_id)
        char_ids = list(states.keys())
        relationships = rel_mgr.get_or_create_all(char_ids)
        behavior_constraints = ""
        if self.behavior_manager:
            parts = []
            for char_id, state in states.items():
                behavior = self.behavior_manager.get_or_infer(char_id)
                parts.append(f"## {state.character_name}\n{behavior.to_prompt()}")
            behavior_constraints = "\n\n".join(parts) if parts else ""

        return states, relationships, behavior_constraints
