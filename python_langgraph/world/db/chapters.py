"""Chapter record table-domain helpers for WorldStateDB."""

from typing import Iterable, List, Optional


class ChapterDBMixin:
    """CRUD helpers for the chapter_records table."""

    def record_chapter(self, work_id: str, title: str, arc_id: Optional[str] = None,
                       summary: str = "", word_count: int = 0,
                       content_preview: str = "",
                       tension_before: int = 50, tension_after: int = 50,
                       chapter_order: int = 0) -> str:
        """纯 INSERT，无生产调用方——新代码一律用 ``upsert_chapter_record``。

        chapter_order 是 (work_id, chapter_order) 自然键的一半，已由部分唯一索引
        ``uq_chapter_records_work_order`` 保护：order > 0 时重复写入直接
        IntegrityError。保留它只为测试构造「索引之前的旧数据」。
        """
        from ..world_state_db import _now, _uid

        self.ensure_work(work_id)
        cid = _uid("ch")
        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO chapter_records (id, work_id, arc_id, title, content_preview, summary, word_count, tension_before, tension_after, chapter_order, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (cid, work_id, arc_id, title, content_preview, summary, word_count,
                 tension_before, tension_after, chapter_order, now),
            )
        return cid

    def upsert_chapter_record(self, work_id: str, title: str, arc_id: Optional[str] = None,
                              summary: str = "", word_count: int = 0,
                              content_preview: str = "",
                              tension_before: int = 50, tension_after: int = 50,
                              chapter_order: int = 0) -> str:
        """Insert or update the chapter record for a stable work/order pair."""
        from ..world_state_db import _now, _uid

        self.ensure_work(work_id)
        now = _now()
        with self.write_transaction() as conn:
            existing = None
            if int(chapter_order or 0) > 0:
                existing = conn.execute(
                    "SELECT id FROM chapter_records WHERE work_id = ? AND chapter_order = ? ORDER BY created_at ASC LIMIT 1",
                    (work_id, int(chapter_order)),
                ).fetchone()
            if existing:
                cid = existing["id"] if hasattr(existing, "keys") else existing[0]
                conn.execute(
                    "UPDATE chapter_records SET arc_id = ?, title = ?, content_preview = ?, summary = ?, word_count = ?, tension_before = ?, tension_after = ? WHERE id = ?",
                    (arc_id, title, content_preview, summary, word_count, tension_before, tension_after, cid),
                )
                return cid
            cid = _uid("ch")
            conn.execute(
                "INSERT INTO chapter_records (id, work_id, arc_id, title, content_preview, summary, word_count, tension_before, tension_after, chapter_order, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (cid, work_id, arc_id, title, content_preview, summary, word_count,
                 tension_before, tension_after, int(chapter_order or 0), now),
            )
            return cid

    def prune_chapter_records(self, work_id: str, keep_orders: Iterable[int]) -> int:
        """Drop records the workspace no longer has, and collapse duplicate orders.

        chapter_records is a derived index keyed on (work_id, chapter_order).
        Deleting a chapter renumbers every later chapter, so the now-unused tail
        row must go — otherwise ``upsert_chapter_record`` keeps matching it and
        every chapter after the deleted one reads one slot off. Duplicates are
        collapsed to the earliest row, which is the one upsert already targets.

        Returns:
            Number of rows deleted.
        """
        keep = {int(order) for order in keep_orders if int(order) > 0}
        rows = self.get_conn().execute(
            "SELECT id, chapter_order FROM chapter_records WHERE work_id = ? "
            "ORDER BY chapter_order ASC, created_at ASC",
            (work_id,),
        ).fetchall()

        doomed: List[str] = []
        seen: set = set()
        for row in rows:
            order = int(row["chapter_order"] or 0)
            if order not in keep or order in seen:
                doomed.append(row["id"])
            else:
                seen.add(order)

        if not doomed:
            return 0
        with self.write_transaction() as conn:
            conn.executemany(
                "DELETE FROM chapter_records WHERE id = ?", [(cid,) for cid in doomed]
            )
        return len(doomed)

    def get_chapters(self, work_id: str, limit: int = 20) -> List[dict]:
        rows = self.get_conn().execute(
            "SELECT * FROM chapter_records WHERE work_id = ? ORDER BY chapter_order DESC LIMIT ?",
            (work_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_chapter_count(self, work_id: str) -> int:
        row = self.get_conn().execute(
            "SELECT COUNT(*) as cnt FROM chapter_records WHERE work_id = ?", (work_id,)
        ).fetchone()
        return row["cnt"] if row else 0

    def get_recent_chapters(self, work_id: str, n: int = 3) -> List[dict]:
        return self.get_chapters(work_id, limit=n)
