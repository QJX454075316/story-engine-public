"""Memory item table-domain helpers for WorldStateDB."""

import json
from typing import List, Optional


class MemoryDBMixin:
    """CRUD helpers for the memory_items table."""

    def add_memory_item(self, work_id: str, character_id: str, layer: str,
                        content: str, importance: int = 5,
                        metadata: Optional[dict] = None) -> str:
        from ..world_state_db import _now, _uid

        mid = _uid("mem")
        now = _now()
        meta = json.dumps(metadata or {}, ensure_ascii=False)
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO memory_items (id, work_id, character_id, layer, content, metadata, importance, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (mid, work_id, character_id, layer, content, meta, importance, now),
            )
        return mid

    def get_memory_items(self, work_id: str, character_id: str,
                         layer: Optional[str] = None, limit: int = 50) -> List[dict]:
        if layer:
            rows = self.get_conn().execute(
                "SELECT * FROM memory_items WHERE work_id = ? AND character_id = ? AND layer = ? ORDER BY created_at DESC LIMIT ?",
                (work_id, character_id, layer, limit),
            ).fetchall()
        else:
            rows = self.get_conn().execute(
                "SELECT * FROM memory_items WHERE work_id = ? AND character_id = ? ORDER BY created_at DESC LIMIT ?",
                (work_id, character_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_memory_stats(self, work_id: str) -> dict:
        rows = self.get_conn().execute(
            "SELECT layer, COUNT(*) as cnt FROM memory_items WHERE work_id = ? GROUP BY layer",
            (work_id,),
        ).fetchall()
        return {r["layer"]: r["cnt"] for r in rows}
