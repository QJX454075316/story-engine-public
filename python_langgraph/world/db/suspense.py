"""Suspense item table-domain helpers for WorldStateDB."""

import json
from typing import List


class SuspenseDBMixin:
    """CRUD helpers for the suspense_items table."""

    def upsert_suspense_item(self, work_id: str, data: dict) -> str:
        from ..world_state_db import _now, _uid

        sid = data.get("suspense_id", _uid("susp"))
        now = _now()
        with self.write_transaction() as conn:
            existing = conn.execute("SELECT id FROM suspense_items WHERE id=?", (sid,)).fetchone()
            if existing:
                conn.execute(
                    "UPDATE suspense_items SET status=?, resolution_summary=?, resolved_chapter=?, resolved_at=? WHERE id=?",
                    (data.get("status", "open"), data.get("resolution_summary", ""),
                     data.get("resolved_chapter", 0), data.get("resolved_at"), sid),
                )
            else:
                conn.execute(
                    "INSERT INTO suspense_items (id, work_id, question, created_chapter, urgency, expected_resolution_start, expected_resolution_end, status, related_facts, related_characters, resolution_summary, resolved_chapter, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (sid, work_id, data.get("question", ""), data.get("created_chapter", 0),
                     data.get("urgency", 5), data.get("expected_resolution_start", 0),
                     data.get("expected_resolution_end", 0), data.get("status", "open"),
                     json.dumps(data.get("related_facts", []), ensure_ascii=False),
                     json.dumps(data.get("related_characters", []), ensure_ascii=False),
                     data.get("resolution_summary", ""), data.get("resolved_chapter", 0), now),
                )
        return sid

    def get_suspense_items(self, work_id: str, status: str = None) -> List[dict]:
        conn = self.get_conn()
        if status:
            rows = conn.execute(
                "SELECT * FROM suspense_items WHERE work_id=? AND status=? ORDER BY created_chapter ASC",
                (work_id, status),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM suspense_items WHERE work_id=? ORDER BY created_chapter ASC",
                (work_id,),
            ).fetchall()
        return [{
            "suspense_id": r["id"], "question": r["question"],
            "created_chapter": r["created_chapter"], "urgency": r["urgency"],
            "expected_resolution_start": r["expected_resolution_start"],
            "expected_resolution_end": r["expected_resolution_end"],
            "status": r["status"],
            "related_facts": json.loads(r["related_facts"]),
            "related_characters": json.loads(r["related_characters"]),
            "resolution_summary": r["resolution_summary"],
            "resolved_chapter": r["resolved_chapter"],
            "created_at": r["created_at"], "resolved_at": r["resolved_at"],
        } for r in rows]
