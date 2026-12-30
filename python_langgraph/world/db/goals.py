"""Character goal table-domain helpers for WorldStateDB."""

import json
from typing import List, Optional


class GoalDBMixin:
    """CRUD helpers for the character_goals table."""

    def create_goal(self, work_id: str, character_id: str, title: str,
                    description: str = "", priority: int = 2, category: str = "short_term",
                    motivation: str = "", deadline: Optional[str] = None,
                    parent_goal_id: Optional[str] = None, source: str = "user",
                    milestones: Optional[List[dict]] = None) -> str:
        from ..world_state_db import _logger, _now, _uid

        gid = _uid("goal")
        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO character_goals (id, work_id, character_id, title, description, status, priority, category, progress, parent_goal_id, sub_goal_ids, blocking_goal_ids, milestones, motivation, deadline, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, 0.0, ?, '[]', '[]', ?, ?, ?, ?, ?, ?)",
                (gid, work_id, character_id, title, description, priority, category,
                 parent_goal_id, json.dumps(milestones or [], ensure_ascii=False),
                 motivation, deadline, source, now, now),
            )
        _logger.info(f"Created goal: {title} ({gid}) for {character_id}")
        return gid

    def get_goal(self, goal_id: str) -> Optional[dict]:
        row = self.get_conn().execute(
            "SELECT * FROM character_goals WHERE id = ?", (goal_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"], "work_id": row["work_id"], "character_id": row["character_id"],
            "title": row["title"], "description": row["description"], "status": row["status"],
            "priority": row["priority"], "category": row["category"], "progress": row["progress"],
            "parent_goal_id": row["parent_goal_id"],
            "sub_goal_ids": json.loads(row["sub_goal_ids"]),
            "blocking_goal_ids": json.loads(row["blocking_goal_ids"]),
            "milestones": json.loads(row["milestones"]),
            "motivation": row["motivation"], "deadline": row["deadline"],
            "source": row["source"], "created_at": row["created_at"],
            "updated_at": row["updated_at"], "completed_at": row["completed_at"],
        }

    def update_goal(self, goal_id: str, **kwargs) -> bool:
        from ..world_state_db import _now

        if not kwargs:
            return False
        sets = ", ".join(f"{k} = ?" for k in kwargs) + ", updated_at = ?"
        vals = []
        for k, v in kwargs.items():
            vals.append(json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
        vals.append(_now())
        vals.append(goal_id)
        with self.write_transaction() as conn:
            conn.execute(f"UPDATE character_goals SET {sets} WHERE id = ?", vals)
        return True

    def delete_goal(self, goal_id: str) -> bool:
        with self.write_transaction() as conn:
            conn.execute("DELETE FROM character_goals WHERE id = ?", (goal_id,))
        return True

    def get_character_goals(self, work_id: str, character_id: str,
                            status: Optional[str] = None) -> List[dict]:
        if status:
            rows = self.get_conn().execute(
                "SELECT * FROM character_goals WHERE work_id = ? AND character_id = ? AND status = ? ORDER BY priority ASC, created_at DESC",
                (work_id, character_id, status),
            ).fetchall()
        else:
            rows = self.get_conn().execute(
                "SELECT * FROM character_goals WHERE work_id = ? AND character_id = ? ORDER BY priority ASC, created_at DESC",
                (work_id, character_id),
            ).fetchall()
        return [{
            "id": r["id"], "work_id": r["work_id"], "character_id": r["character_id"],
            "title": r["title"], "description": r["description"], "status": r["status"],
            "priority": r["priority"], "category": r["category"], "progress": r["progress"],
            "parent_goal_id": r["parent_goal_id"],
            "sub_goal_ids": json.loads(r["sub_goal_ids"]),
            "blocking_goal_ids": json.loads(r["blocking_goal_ids"]),
            "milestones": json.loads(r["milestones"]),
            "motivation": r["motivation"], "deadline": r["deadline"],
            "source": r["source"], "created_at": r["created_at"],
            "updated_at": r["updated_at"], "completed_at": r["completed_at"],
        } for r in rows]

    def get_all_work_goals(self, work_id: str, status: Optional[str] = None) -> List[dict]:
        if status:
            rows = self.get_conn().execute(
                "SELECT * FROM character_goals WHERE work_id = ? AND status = ? ORDER BY priority ASC",
                (work_id, status),
            ).fetchall()
        else:
            rows = self.get_conn().execute(
                "SELECT * FROM character_goals WHERE work_id = ? ORDER BY priority ASC",
                (work_id,),
            ).fetchall()
        return [{
            "id": r["id"], "work_id": r["work_id"], "character_id": r["character_id"],
            "title": r["title"], "description": r["description"], "status": r["status"],
            "priority": r["priority"], "category": r["category"], "progress": r["progress"],
            "parent_goal_id": r["parent_goal_id"],
            "sub_goal_ids": json.loads(r["sub_goal_ids"]),
            "blocking_goal_ids": json.loads(r["blocking_goal_ids"]),
            "milestones": json.loads(r["milestones"]),
            "motivation": r["motivation"], "deadline": r["deadline"],
            "source": r["source"], "created_at": r["created_at"],
            "updated_at": r["updated_at"], "completed_at": r["completed_at"],
        } for r in rows]
