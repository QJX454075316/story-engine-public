"""Active conflict table-domain helpers for WorldStateDB."""

import json
from typing import List, Optional


class ConflictDBMixin:
    """CRUD helpers for the active_conflicts table."""

    def create_conflict(self, work_id: str, conflict_type: str, title: str,
                        description: str = "", participant_ids: Optional[List[str]] = None,
                        goal_ids: Optional[List[str]] = None, stakes: str = "",
                        origin_event: str = "", template_used: str = "",
                        tension_contribution: int = 0) -> str:
        from ..world_state_db import _logger, _now, _uid

        cid = _uid("conflict")
        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO active_conflicts (id, work_id, conflict_type, title, description, participant_ids, goal_ids, status, escalation_level, stakes, origin_event, events, tension_contribution, resolution_summary, template_used, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'latent', 1, ?, ?, '[]', ?, '', ?, ?, ?)",
                (cid, work_id, conflict_type, title, description,
                 json.dumps(participant_ids or [], ensure_ascii=False),
                 json.dumps(goal_ids or [], ensure_ascii=False),
                 stakes, origin_event, tension_contribution, template_used, now, now),
            )
        _logger.info(f"Created conflict: {title} ({cid})")
        return cid

    def get_conflict(self, conflict_id: str) -> Optional[dict]:
        row = self.get_conn().execute(
            "SELECT * FROM active_conflicts WHERE id = ?", (conflict_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"], "work_id": row["work_id"], "conflict_type": row["conflict_type"],
            "title": row["title"], "description": row["description"],
            "participant_ids": json.loads(row["participant_ids"]),
            "goal_ids": json.loads(row["goal_ids"]),
            "status": row["status"], "escalation_level": row["escalation_level"],
            "stakes": row["stakes"], "origin_event": row["origin_event"],
            "events": json.loads(row["events"]),
            "tension_contribution": row["tension_contribution"],
            "resolution_summary": row["resolution_summary"],
            "template_used": row["template_used"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "resolved_at": row["resolved_at"],
        }

    def update_conflict(self, conflict_id: str, **kwargs) -> bool:
        from ..world_state_db import _now

        if not kwargs:
            return False
        sets = ", ".join(f"{k} = ?" for k in kwargs) + ", updated_at = ?"
        vals = []
        for k, v in kwargs.items():
            vals.append(json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
        vals.append(_now())
        vals.append(conflict_id)
        with self.write_transaction() as conn:
            conn.execute(f"UPDATE active_conflicts SET {sets} WHERE id = ?", vals)
        return True

    def delete_conflict(self, conflict_id: str) -> bool:
        with self.write_transaction() as conn:
            conn.execute("DELETE FROM active_conflicts WHERE id = ?", (conflict_id,))
        return True

    def get_active_conflicts(self, work_id: str, status: Optional[str] = None,
                              character_id: Optional[str] = None) -> List[dict]:
        conn = self.get_conn()
        if character_id:
            rows = conn.execute(
                "SELECT * FROM active_conflicts WHERE work_id = ? AND participant_ids LIKE ? ORDER BY escalation_level DESC",
                (work_id, f"%{character_id}%"),
            ).fetchall()
        elif status:
            rows = conn.execute(
                "SELECT * FROM active_conflicts WHERE work_id = ? AND status = ? ORDER BY escalation_level DESC",
                (work_id, status),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM active_conflicts WHERE work_id = ? AND status != 'resolved' ORDER BY escalation_level DESC",
                (work_id,),
            ).fetchall()
        return [{
            "id": r["id"], "work_id": r["work_id"], "conflict_type": r["conflict_type"],
            "title": r["title"], "description": r["description"],
            "participant_ids": json.loads(r["participant_ids"]),
            "goal_ids": json.loads(r["goal_ids"]),
            "status": r["status"], "escalation_level": r["escalation_level"],
            "stakes": r["stakes"], "origin_event": r["origin_event"],
            "events": json.loads(r["events"]),
            "tension_contribution": r["tension_contribution"],
            "resolution_summary": r["resolution_summary"],
            "template_used": r["template_used"],
            "created_at": r["created_at"], "updated_at": r["updated_at"],
            "resolved_at": r["resolved_at"],
        } for r in rows]
