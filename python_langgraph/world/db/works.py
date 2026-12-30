"""Work table-domain helpers for WorldStateDB."""

import json
from typing import List, Optional


class WorkDBMixin:
    """CRUD helpers for the works table."""

    def create_work(self, title: str, genre: str = "其他") -> str:
        from ..world_state_db import _logger, _now, _uid

        work_id = _uid("work")
        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO works (id, title, genre, metadata, created_at, updated_at) VALUES (?, ?, ?, '{}', ?, ?)",
                (work_id, title, genre, now, now),
            )
        _logger.info(f"Created work: {title} ({work_id})")
        return work_id

    def ensure_work(self, work_id: str, title: str = "未命名", genre: str = "其他") -> None:
        """Ensure a work row exists (INSERT OR IGNORE)."""
        from ..world_state_db import _now

        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO works (id, title, genre, metadata, created_at, updated_at) VALUES (?, ?, ?, '{}', ?, ?)",
                (work_id, title, genre, now, now),
            )

    def get_work(self, work_id: str) -> Optional[dict]:
        conn = self.get_conn()
        row = conn.execute("SELECT * FROM works WHERE id = ?", (work_id,)).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"], "title": row["title"], "genre": row["genre"],
            "metadata": json.loads(row["metadata"]),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        }

    def update_work(self, work_id: str, **kwargs) -> bool:
        from ..world_state_db import _now

        if not kwargs:
            return False
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        with self.write_transaction() as conn:
            conn.execute(f"UPDATE works SET {sets}, updated_at = ? WHERE id = ?",
                         list(kwargs.values()) + [_now(), work_id])
        return True

    def list_works(self) -> List[dict]:
        conn = self.get_conn()
        rows = conn.execute("SELECT * FROM works ORDER BY updated_at DESC").fetchall()
        return [
            {"id": r["id"], "title": r["title"], "genre": r["genre"],
             "metadata": json.loads(r["metadata"]),
             "created_at": r["created_at"], "updated_at": r["updated_at"]}
            for r in rows
        ]

    def _work_scoped_tables(self, conn) -> List[str]:
        """所有带 work_id 列的表。

        以前这里是写死的 19 个表名，schema 长到 31 张后漏了 11 张；漏掉的行不只
        是残留——它们对 works(id) 有外键，会让最后那条 DELETE FROM works 直接
        IntegrityError。改成运行时反查，以后加表不会再漏。
        """
        names = [
            row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        scoped = []
        for table in names:
            cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
            if any(col["name"] == "work_id" for col in cols):
                scoped.append(table)
        return scoped

    def delete_work(self, work_id: str) -> bool:
        with self.write_transaction() as conn:
            for table in self._work_scoped_tables(conn):
                conn.execute(f"DELETE FROM {table} WHERE work_id = ?", (work_id,))
            conn.execute("DELETE FROM works WHERE id = ?", (work_id,))
        return True
