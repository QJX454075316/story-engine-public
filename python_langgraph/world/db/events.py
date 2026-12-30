"""Story event table-domain helpers for WorldStateDB."""

import json
from typing import Any, Dict, List, Optional


class EventDBMixin:
    """CRUD helpers for the story_events table."""

    def create_event(self, work_id: str, event_type: str, title: str,
                     description: str = "", characters: Optional[List[str]] = None,
                     location: Optional[str] = None, importance: int = 5,
                     chapter_id: Optional[str] = None,
                     arc_ids: Optional[List[str]] = None,
                     state_changes: Optional[Dict[str, Any]] = None,
                     relationship_changes: Optional[List[Dict]] = None) -> "StoryEvent":
        from ..world_state_db import StoryEvent, _now, _uid

        eid = _uid("evt")
        now = _now()
        chars = json.dumps(characters or [], ensure_ascii=False)
        arc_ids_json = json.dumps(arc_ids or [], ensure_ascii=False)
        state_changes_json = json.dumps(state_changes or {}, ensure_ascii=False)
        rel_changes_json = json.dumps(relationship_changes or [], ensure_ascii=False)
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO story_events (id, work_id, chapter_id, event_type, title, description, characters, location, importance, created_at, status, arc_ids, state_changes, relationship_changes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
                (eid, work_id, chapter_id, event_type, title, description, chars, location, importance, now, arc_ids_json, state_changes_json, rel_changes_json),
            )
        return StoryEvent(
            id=eid, work_id=work_id, chapter_id=chapter_id, event_type=event_type,
            title=title, description=description, characters=characters or [],
            location=location, importance=importance, created_at=now, status="pending",
            arc_ids=arc_ids or [], state_changes=state_changes or {},
            relationship_changes=relationship_changes or [],
        )

    def get_events(self, work_id: str, limit: int = 50, offset: int = 0) -> List["StoryEvent"]:
        from ..world_state_db import StoryEvent

        rows = self.get_conn().execute(
            "SELECT * FROM story_events WHERE work_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (work_id, limit, offset),
        ).fetchall()
        return [StoryEvent.from_row(r) for r in rows]

    def get_events_by_character(self, work_id: str, character_name: str) -> List["StoryEvent"]:
        from ..world_state_db import StoryEvent

        rows = self.get_conn().execute(
            "SELECT * FROM story_events WHERE work_id = ? AND characters LIKE ? ORDER BY created_at DESC",
            (work_id, f'%"{character_name}"%'),
        ).fetchall()
        return [StoryEvent.from_row(r) for r in rows]

    def get_events_by_type(self, work_id: str, event_type: str) -> List["StoryEvent"]:
        from ..world_state_db import StoryEvent

        rows = self.get_conn().execute(
            "SELECT * FROM story_events WHERE work_id = ? AND event_type = ? ORDER BY created_at DESC",
            (work_id, event_type),
        ).fetchall()
        return [StoryEvent.from_row(r) for r in rows]

    def get_pending_events(self, work_id: str) -> List["StoryEvent"]:
        from ..world_state_db import StoryEvent

        rows = self.get_conn().execute(
            "SELECT * FROM story_events WHERE work_id = ? AND status = 'pending' ORDER BY importance DESC",
            (work_id,),
        ).fetchall()
        return [StoryEvent.from_row(r) for r in rows]

    def update_event_status(self, event_id: str, status: str) -> bool:
        with self.write_transaction() as conn:
            conn.execute(
                "UPDATE story_events SET status = ? WHERE id = ?", (status, event_id)
            )
        return True
