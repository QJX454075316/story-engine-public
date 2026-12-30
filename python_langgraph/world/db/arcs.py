"""Arc table-domain helpers for WorldStateDB."""

from typing import Dict, List, Optional


class ArcDBMixin:
    """CRUD helpers for arc definitions and arc state history."""

    def create_arc(self, work_id: str, level: str, title: str,
                   parent_id: Optional[str] = None, description: str = "",
                   arc_order: int = 0, arc_type: str = "plot_arc",
                   current_progress: float = 0.0,
                   start_chapter: Optional[int] = None,
                   end_chapter: Optional[int] = None) -> "ArcDefinition":
        from ..world_state_db import ArcDefinition, _now, _uid

        aid = _uid("arc")
        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO arc_definitions (id, work_id, parent_id, level, title, description, status, arc_order, metadata, created_at, updated_at, arc_type, current_progress, start_chapter, end_chapter) VALUES (?, ?, ?, ?, ?, ?, 'planned', ?, '{}', ?, ?, ?, ?, ?, ?)",
                (aid, work_id, parent_id, level, title, description, arc_order, now, now, arc_type, current_progress, start_chapter, end_chapter),
            )
        return ArcDefinition(
            id=aid, work_id=work_id, parent_id=parent_id, level=level,
            title=title, description=description, status="planned",
            arc_order=arc_order, created_at=now, updated_at=now,
            arc_type=arc_type, current_progress=current_progress,
            start_chapter=start_chapter, end_chapter=end_chapter,
        )

    def get_arc(self, arc_id: str) -> Optional["ArcDefinition"]:
        from ..world_state_db import ArcDefinition

        row = self.get_conn().execute(
            "SELECT * FROM arc_definitions WHERE id = ?", (arc_id,)
        ).fetchone()
        return ArcDefinition.from_row(row) if row else None

    def get_arcs_by_level(self, work_id: str, level: str) -> List["ArcDefinition"]:
        from ..world_state_db import ArcDefinition

        rows = self.get_conn().execute(
            "SELECT * FROM arc_definitions WHERE work_id = ? AND level = ? ORDER BY arc_order",
            (work_id, level),
        ).fetchall()
        return [ArcDefinition.from_row(r) for r in rows]

    def get_arcs_by_type(self, work_id: str, arc_type: str) -> List["ArcDefinition"]:
        from ..world_state_db import ArcDefinition

        rows = self.get_conn().execute(
            "SELECT * FROM arc_definitions WHERE work_id = ? AND arc_type = ? ORDER BY arc_order",
            (work_id, arc_type),
        ).fetchall()
        return [ArcDefinition.from_row(r) for r in rows]

    def get_arc_children(self, parent_arc_id: str) -> List["ArcDefinition"]:
        from ..world_state_db import ArcDefinition

        rows = self.get_conn().execute(
            "SELECT * FROM arc_definitions WHERE parent_id = ? ORDER BY arc_order",
            (parent_arc_id,),
        ).fetchall()
        return [ArcDefinition.from_row(r) for r in rows]

    def get_arc_tree(self, work_id: str) -> List[dict]:
        """Return full arc hierarchy as nested dicts."""
        from ..world_state_db import ArcDefinition

        arcs = self.get_conn().execute(
            "SELECT * FROM arc_definitions WHERE work_id = ? ORDER BY level, arc_order",
            (work_id,),
        ).fetchall()
        arc_list = [ArcDefinition.from_row(r).to_dict() for r in arcs]
        # Build tree: attach children to parents
        by_id: Dict[str, dict] = {}
        roots: List[dict] = []
        for a in arc_list:
            a["children"] = []
            by_id[a["id"]] = a
        for a in arc_list:
            pid = a.get("parent_id")
            if pid and pid in by_id:
                by_id[pid]["children"].append(a)
            else:
                roots.append(a)
        return roots

    def update_arc_status(self, arc_id: str, status: str) -> bool:
        from ..world_state_db import _now

        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "UPDATE arc_definitions SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, arc_id),
            )
        return True

    def update_arc(self, arc_id: str, **kwargs) -> bool:
        from ..world_state_db import _now

        if not kwargs:
            return False
        kwargs["updated_at"] = _now()
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        with self.write_transaction() as conn:
            conn.execute(f"UPDATE arc_definitions SET {sets} WHERE id = ?",
                         list(kwargs.values()) + [arc_id])
        return True

    def record_arc_state(self, arc_id: str, state_name: str, state_type: str,
                         chapter_id: int, work_id: str = "") -> str:
        from ..world_state_db import _now, _uid

        sid = _uid("as")
        with self.write_transaction() as conn:
            conn.execute(
                """INSERT INTO arc_states
                   (id, work_id, arc_id, state_name, state_type, entered_chapter, entered_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (sid, work_id, arc_id, state_name, state_type, chapter_id, _now()),
            )
        return sid

    def get_arc_state_history(self, arc_id: str, limit: int = 20) -> List[dict]:
        conn = self.get_conn()
        rows = conn.execute(
            "SELECT * FROM arc_states WHERE arc_id=? ORDER BY entered_chapter DESC LIMIT ?",
            (arc_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_all_arc_states(self, work_id: str = "") -> List[dict]:
        conn = self.get_conn()
        if work_id:
            rows = conn.execute(
                """SELECT as2.* FROM arc_states as2
                   INNER JOIN (
                       SELECT arc_id, MAX(entered_chapter) as max_ch
                       FROM arc_states GROUP BY arc_id
                   ) latest ON as2.arc_id = latest.arc_id AND as2.entered_chapter = latest.max_ch
                   WHERE as2.work_id=?""",
                (work_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT as2.* FROM arc_states as2
                   INNER JOIN (
                       SELECT arc_id, MAX(entered_chapter) as max_ch
                       FROM arc_states GROUP BY arc_id
                   ) latest ON as2.arc_id = latest.arc_id AND as2.entered_chapter = latest.max_ch"""
            ).fetchall()
        return [dict(r) for r in rows]
