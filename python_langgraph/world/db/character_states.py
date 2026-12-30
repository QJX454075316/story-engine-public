"""Character state table-domain helpers for WorldStateDB."""

import json
from typing import Any, List, Optional


class CharacterStateDBMixin:
    """CRUD helpers for legacy and v2 character state tables."""

    def get_character_state(self, work_id: str, character_id: str) -> Optional["CharacterStateRecord"]:
        from ..world_state_db import CharacterStateRecord

        row = self.get_conn().execute(
            "SELECT * FROM character_states WHERE work_id = ? AND character_id = ?",
            (work_id, character_id),
        ).fetchone()
        return CharacterStateRecord.from_row(row) if row else None

    def upsert_character_state(self, work_id: str, character_id: str, **kwargs) -> "CharacterStateRecord":
        from ..world_state_db import CharacterStateRecord, _now, _uid

        now = _now()
        with self.write_transaction() as conn:
            existing = self.get_character_state(work_id, character_id)
            if existing:
                sets = ", ".join(f"{k} = ?" for k in kwargs) + ", updated_at = ?"
                vals = list(kwargs.values()) + [now, existing.id]
                conn.execute(f"UPDATE character_states SET {sets} WHERE id = ?", vals)
                # Return updated
                return self.get_character_state(work_id, character_id)  # type: ignore
            else:
                rec_id = _uid("cs")
                fields = ["id", "work_id", "character_id"]
                placeholders = ["?", "?", "?"]
                vals: List[Any] = [rec_id, work_id, character_id]
                defaults = {
                    "power_level": 10, "emotional_state": "平静", "location": "",
                    "active_goals": "[]", "last_seen_chapter": None, "updated_at": now,
                }
                for k, v in defaults.items():
                    if k not in kwargs:
                        kwargs[k] = v
                for k, v in kwargs.items():
                    fields.append(k)
                    placeholders.append("?")
                    vals.append(json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
                conn.execute(
                    f"INSERT INTO character_states ({', '.join(fields)}) VALUES ({', '.join(placeholders)})",
                    vals,
                )
                return CharacterStateRecord(
                    id=rec_id, work_id=work_id, character_id=character_id, **kwargs,
                )

    def get_active_characters(self, work_id: str, chapter_id: Optional[str] = None) -> List[dict]:
        from ..world_state_db import CharacterStateRecord

        rows = self.get_conn().execute(
            "SELECT * FROM character_states WHERE work_id = ? ORDER BY updated_at DESC",
            (work_id,),
        ).fetchall()
        return [CharacterStateRecord.from_row(r).to_dict() for r in rows]

    def upsert_character_state_v2(self, state_data: dict, work_id: str = "") -> str:
        from ..world_state_db import _now, _uid

        char_id = state_data.get("character_id", "")
        wid = work_id or state_data.get("work_id", "")
        now = _now()
        with self.write_transaction() as conn:
            existing = conn.execute(
                "SELECT id, version FROM character_states_v2 WHERE work_id = ? AND character_id = ?",
                (wid, char_id),
            ).fetchone()
            if existing:
                new_version = existing["version"] + 1
                conn.execute(
                    "UPDATE character_states_v2 SET state_data = ?, character_name = ?, last_updated_chapter = ?, version = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(state_data, ensure_ascii=False), state_data.get("character_name", ""), state_data.get("last_updated_chapter", 0), new_version, now, existing["id"]),
                )
                return existing["id"]
            else:
                sid = _uid("stv2")
                conn.execute(
                    "INSERT INTO character_states_v2 (id, work_id, character_id, character_name, state_data, last_updated_chapter, version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                    (sid, wid, char_id, state_data.get("character_name", ""), json.dumps(state_data, ensure_ascii=False), state_data.get("last_updated_chapter", 0), now, now),
                )
                return sid

    def get_character_state_v2(self, character_id: str, work_id: str = "") -> Optional[dict]:
        conn = self.get_conn()
        if work_id:
            row = conn.execute(
                "SELECT state_data FROM character_states_v2 WHERE work_id = ? AND character_id = ? ORDER BY version DESC LIMIT 1",
                (work_id, character_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT state_data FROM character_states_v2 WHERE character_id = ? ORDER BY version DESC LIMIT 1",
                (character_id,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["state_data"])

    def get_all_character_states_v2(self, work_id: str) -> List[dict]:
        rows = self.get_conn().execute(
            "SELECT state_data FROM character_states_v2 WHERE work_id = ? ORDER BY character_name",
            (work_id,),
        ).fetchall()
        return [json.loads(r["state_data"]) for r in rows]
