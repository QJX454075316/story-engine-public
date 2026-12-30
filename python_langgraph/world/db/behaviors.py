"""Behavior and relationship table-domain helpers for WorldStateDB."""

import json
from typing import List, Optional


class BehaviorDBMixin:
    """CRUD helpers for behavior, relationship matrix, and chapter event log tables."""

    def upsert_character_behavior(self, behavior_data: dict, work_id: str = "") -> str:
        from ..world_state_db import _now, _uid

        char_id = behavior_data.get("character_id", "")
        wid = work_id or behavior_data.get("work_id", "")
        now = _now()
        with self.write_transaction() as conn:
            existing = conn.execute(
                "SELECT id, version FROM character_behaviors WHERE work_id = ? AND character_id = ?",
                (wid, char_id),
            ).fetchone()
            if existing:
                new_version = existing["version"] + 1
                conn.execute(
                    "UPDATE character_behaviors SET behavior_data = ?, version = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(behavior_data, ensure_ascii=False), new_version, now, existing["id"]),
                )
                return existing["id"]
            else:
                bid = _uid("beh")
                conn.execute(
                    "INSERT INTO character_behaviors (id, work_id, character_id, behavior_data, version, created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                    (bid, wid, char_id, json.dumps(behavior_data, ensure_ascii=False), now, now),
                )
                return bid

    def get_character_behavior(self, character_id: str, work_id: str = "") -> Optional[dict]:
        conn = self.get_conn()
        if work_id:
            row = conn.execute(
                "SELECT behavior_data FROM character_behaviors WHERE work_id = ? AND character_id = ? ORDER BY version DESC LIMIT 1",
                (work_id, character_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT behavior_data FROM character_behaviors WHERE character_id = ? ORDER BY version DESC LIMIT 1",
                (character_id,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["behavior_data"])

    def get_all_character_behaviors(self, work_id: str) -> List[dict]:
        rows = self.get_conn().execute(
            "SELECT behavior_data FROM character_behaviors WHERE work_id = ? ORDER BY character_id",
            (work_id,),
        ).fetchall()
        return [json.loads(r["behavior_data"]) for r in rows]

    def upsert_relationship_matrix(self, matrix_data: dict, work_id: str = "") -> str:
        from ..world_state_db import _now, _uid

        source = matrix_data.get("source_id", "")
        target = matrix_data.get("target_id", "")
        wid = work_id or matrix_data.get("work_id", "")
        s1, s2 = sorted([source, target])
        now = _now()
        with self.write_transaction() as conn:
            existing = conn.execute(
                "SELECT id, version FROM relationship_matrices WHERE work_id = ? AND source_id = ? AND target_id = ?",
                (wid, s1, s2),
            ).fetchone()
            if existing:
                new_version = existing["version"] + 1
                conn.execute(
                    "UPDATE relationship_matrices SET matrix_data = ?, version = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(matrix_data, ensure_ascii=False), new_version, now, existing["id"]),
                )
                return existing["id"]
            else:
                rid = _uid("relmat")
                conn.execute(
                    "INSERT INTO relationship_matrices (id, work_id, source_id, target_id, matrix_data, version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
                    (rid, wid, s1, s2, json.dumps(matrix_data, ensure_ascii=False), now, now),
                )
                return rid

    def get_relationship_matrix(self, source_id: str, target_id: str, work_id: str = "") -> Optional[dict]:
        conn = self.get_conn()
        s1, s2 = sorted([source_id, target_id])
        if work_id:
            row = conn.execute(
                "SELECT matrix_data FROM relationship_matrices WHERE work_id = ? AND source_id = ? AND target_id = ? ORDER BY version DESC LIMIT 1",
                (work_id, s1, s2),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT matrix_data FROM relationship_matrices WHERE source_id = ? AND target_id = ? ORDER BY version DESC LIMIT 1",
                (s1, s2),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["matrix_data"])

    def get_all_relationship_matrices(self, work_id: str) -> List[dict]:
        rows = self.get_conn().execute(
            "SELECT matrix_data FROM relationship_matrices WHERE work_id = ? ORDER BY source_id, target_id",
            (work_id,),
        ).fetchall()
        return [json.loads(r["matrix_data"]) for r in rows]

    def record_chapter_events(self, work_id: str, chapter_id: int, update_result: dict) -> str:
        from ..world_state_db import _now, _uid

        eid = _uid("chev")
        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO chapter_events_log (id, work_id, chapter_id, events_data, update_summary, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (eid, work_id, chapter_id, json.dumps(update_result, ensure_ascii=False), update_result.get("summary", ""), now),
            )
        return eid

    def get_chapter_events_log(self, work_id: str, chapter_id: Optional[int] = None) -> List[dict]:
        conn = self.get_conn()
        if chapter_id is not None:
            rows = conn.execute(
                "SELECT * FROM chapter_events_log WHERE work_id = ? AND chapter_id = ? ORDER BY created_at DESC",
                (work_id, chapter_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM chapter_events_log WHERE work_id = ? ORDER BY created_at DESC",
                (work_id,),
            ).fetchall()
        return [dict(r) for r in rows]
