"""Engine artifact table-domain helpers for WorldStateDB."""

import json
from typing import Any, List, Optional


class ArtifactDBMixin:
    """CRUD helpers for the engine_artifacts table."""

    def save_engine_artifact(self, work_id: str, artifact_type: str, data: dict,
                             chapter_id: int = None, summary: str = "") -> str:
        """Persist generic outputs from optional engines.

        This is intentionally broad: analytics, narrative checks, dialogue
        plans, memory routing, genre profiles, destiny planning, and
        relationship evolution can all be stored here without custom tables.
        """
        from ..world_state_db import _now, _uid

        aid = _uid("artifact")
        with self.write_transaction() as conn:
            conn.execute(
                """INSERT INTO engine_artifacts
                   (id, work_id, artifact_type, chapter_id, data, summary, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    aid, work_id, artifact_type, chapter_id,
                    json.dumps(data or {}, ensure_ascii=False),
                    summary or "", _now(),
                ),
            )
        return aid

    def save_engine_artifacts_batch(self, work_id: str, artifacts: List[dict]) -> List[str]:
        """Persist multiple engine artifacts in one write transaction."""
        from ..world_state_db import _now, _uid

        if not artifacts:
            return []
        now = _now()
        ids: List[str] = []
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO works (id, title, genre, metadata, created_at, updated_at) VALUES (?, ?, ?, '{}', ?, ?)",
                (work_id, "未命名", "其他", now, now),
            )
            for item in artifacts:
                aid = item.get("id") or _uid("artifact")
                ids.append(aid)
                conn.execute(
                    """INSERT INTO engine_artifacts
                       (id, work_id, artifact_type, chapter_id, data, summary, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        aid,
                        work_id,
                        item.get("artifact_type", ""),
                        item.get("chapter_id"),
                        json.dumps(item.get("data") or {}, ensure_ascii=False),
                        item.get("summary") or "",
                        item.get("created_at") or now,
                    ),
                )
        return ids

    def get_engine_artifacts(self, work_id: str, artifact_type: str = None,
                             chapter_id: int = None, limit: int = 50) -> List[dict]:
        conn = self.get_conn()
        clauses = ["work_id = ?"]
        params: List[Any] = [work_id]
        if artifact_type:
            clauses.append("artifact_type = ?")
            params.append(artifact_type)
        if chapter_id is not None:
            clauses.append("chapter_id = ?")
            params.append(chapter_id)
        params.append(limit)
        rows = conn.execute(
            f"""SELECT * FROM engine_artifacts
                WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC
                LIMIT ?""",
            params,
        ).fetchall()
        result = []
        for r in rows:
            item = dict(r)
            try:
                item["data"] = json.loads(item.get("data") or "{}")
            except Exception:
                item["data"] = {}
            result.append(item)
        return result

    def get_latest_engine_artifact(self, work_id: str, artifact_type: str,
                                   chapter_id: int = None) -> Optional[dict]:
        items = self.get_engine_artifacts(
            work_id=work_id,
            artifact_type=artifact_type,
            chapter_id=chapter_id,
            limit=1,
        )
        return items[0] if items else None
