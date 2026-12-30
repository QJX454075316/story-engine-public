"""Scheduler audit-log table-domain helpers for WorldStateDB."""

from typing import List


class SchedulerDBMixin:
    """CRUD helpers for the scheduler_log table."""

    def log_scheduler_event(self, work_id: str, task_type: str, status: str = "completed",
                            details: str = "") -> str:
        from ..world_state_db import _now, _uid

        lid = _uid("schedlog")
        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO scheduler_log (id, work_id, task_type, status, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (lid, work_id, task_type, status, details, now),
            )
        return lid

    def get_scheduler_logs(self, work_id: str, limit: int = 50) -> List[dict]:
        rows = self.get_conn().execute(
            "SELECT * FROM scheduler_log WHERE work_id = ? ORDER BY created_at DESC LIMIT ?",
            (work_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
