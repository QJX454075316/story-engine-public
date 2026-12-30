"""Scene table-domain helpers for WorldStateDB."""

import json
from typing import List, Optional


class SceneDBMixin:
    """CRUD helpers for the scenes table."""

    def create_scene(self, work_id: str, title: str = "",
                     chapter_id: Optional[str] = None,
                     arc_id: Optional[str] = None,
                     scene_order: int = 0, objective: str = "",
                     conflict: str = "", reveal: str = "",
                     emotional_change: str = "", relationship_change: str = "",
                     characters: Optional[List[str]] = None,
                     location: str = "", word_count_target: int = 800,
                     reader_goal: str = "", emotion_goal: str = "",
                     drama_type: str = "", beats: Optional[List[dict]] = None,
                     tension_start: float = 50.0, tension_end: float = 60.0) -> "SceneRecord":
        from ..world_state_db import SceneRecord, _now, _uid

        sid = _uid("scn")
        now = _now()
        chars = json.dumps(characters or [], ensure_ascii=False)
        beats_json = json.dumps(beats or [], ensure_ascii=False)
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO scenes (id, work_id, chapter_id, arc_id, scene_order, title, objective, conflict, reveal, emotional_change, relationship_change, characters, location, status, word_count_target, reader_goal, emotion_goal, drama_type, beats, tension_start, tension_end, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'planned', ?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, work_id, chapter_id, arc_id, scene_order, title, objective, conflict, reveal, emotional_change, relationship_change, chars, location, word_count_target, reader_goal, emotion_goal, drama_type, beats_json, tension_start, tension_end, now),
            )
        return SceneRecord(
            id=sid, work_id=work_id, chapter_id=chapter_id, arc_id=arc_id,
            scene_order=scene_order, title=title, objective=objective,
            conflict=conflict, reveal=reveal,
            emotional_change=emotional_change, relationship_change=relationship_change,
            characters=characters or [], location=location,
            status="planned", word_count_target=word_count_target,
            reader_goal=reader_goal, emotion_goal=emotion_goal,
            drama_type=drama_type, beats=beats or [],
            tension_start=tension_start, tension_end=tension_end,
            created_at=now,
        )

    def get_scenes(self, work_id: str, chapter_id: Optional[str] = None) -> List["SceneRecord"]:
        from ..world_state_db import SceneRecord

        if chapter_id:
            rows = self.get_conn().execute(
                "SELECT * FROM scenes WHERE work_id = ? AND chapter_id = ? ORDER BY scene_order",
                (work_id, chapter_id),
            ).fetchall()
        else:
            rows = self.get_conn().execute(
                "SELECT * FROM scenes WHERE work_id = ? ORDER BY scene_order",
                (work_id,),
            ).fetchall()
        return [SceneRecord.from_row(r) for r in rows]

    def update_scene(self, scene_id: str, **kwargs) -> bool:
        if not kwargs:
            return False
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        with self.write_transaction() as conn:
            conn.execute(f"UPDATE scenes SET {sets} WHERE id = ?",
                         list(kwargs.values()) + [scene_id])
        return True

    def delete_scenes_for_work(self, work_id: str) -> bool:
        with self.write_transaction() as conn:
            conn.execute("DELETE FROM scenes WHERE work_id = ?", (work_id,))
        return True
