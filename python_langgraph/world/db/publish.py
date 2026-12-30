"""Publish record table-domain helpers for WorldStateDB."""

from typing import List, Optional


class PublishDBMixin:
    """CRUD helpers for the publish_records table.

    写入口唯一：全项目只有 ``upsert_publish_record`` 一处 INSERT。该表在
    NATURAL_KEY_INDEXES 里登记了 (work_id, chapter_id, platform) 唯一索引，
    多一个 INSERT 调用方就会撞 IntegrityError —— 这是刻意的，发布记录重复
    意味着同一章可能被推两次。
    """

    def upsert_publish_record(self, work_id: str, chapter_id: str,
                              platform: str = "fanqie",
                              status: str = "pending",
                              content_hash: str = "",
                              scheduled_at: str = "",
                              platform_book_id: str = "") -> str:
        """Insert or update the publish record for a work/chapter/platform triple.

        更新时刻意不碰 attempts / last_error / published_at / platform_chapter_id：
        重新入队是排期动作，不该抹掉发布历史。那几个字段只由
        ``update_publish_status`` 写。
        """
        from ..world_state_db import _now, _uid

        self.ensure_work(work_id)
        now = _now()
        with self.write_transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM publish_records WHERE work_id = ? AND chapter_id = ? AND platform = ?",
                (work_id, chapter_id, platform),
            ).fetchone()
            if existing:
                pid = existing["id"] if hasattr(existing, "keys") else existing[0]
                conn.execute(
                    "UPDATE publish_records SET status = ?, content_hash = ?, "
                    "scheduled_at = ?, platform_book_id = ? WHERE id = ?",
                    (status, content_hash, scheduled_at, platform_book_id, pid),
                )
                return pid
            pid = _uid("pub")
            conn.execute(
                "INSERT INTO publish_records (id, work_id, chapter_id, platform, "
                "platform_book_id, platform_chapter_id, status, content_hash, "
                "attempts, last_error, scheduled_at, published_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, '', ?, ?, 0, '', ?, '', ?)",
                (pid, work_id, chapter_id, platform, platform_book_id,
                 status, content_hash, scheduled_at, now),
            )
            return pid

    def get_publish_records(self, work_id: str, platform: str = "fanqie",
                            status: Optional[str] = None) -> List[dict]:
        sql = "SELECT * FROM publish_records WHERE work_id = ? AND platform = ?"
        params: list = [work_id, platform]
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY scheduled_at ASC, created_at ASC"
        rows = self.get_conn().execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def delete_publish_record(self, record_id: str) -> bool:
        """删除一条发布记录（UI 撤回）。

        published 的记录拒绝删除：那是已经推上平台的事实，删掉之后幂等
        规则 1 就再也拦不住同一章被第二次发出去。

        检查与删除需在同一写事务内原子化，防止并发调度线程在检查和
        删除之间修改 status。
        """
        with self.write_transaction() as conn:
            row = conn.execute(
                "SELECT status FROM publish_records WHERE id = ?", (record_id,)
            ).fetchone()
            if row is None:
                return False
            status = row["status"] if hasattr(row, "keys") else row[0]
            if status == "published":
                return False
            conn.execute("DELETE FROM publish_records WHERE id = ?", (record_id,))
        return True

    def update_publish_status(self, record_id: str, status: str,
                              platform_chapter_id: Optional[str] = None,
                              last_error: Optional[str] = None,
                              published_at: Optional[str] = None,
                              bump_attempts: bool = False,
                              scheduled_at: Optional[str] = None) -> None:
        sets = ["status = ?"]
        params: list = [status]
        if scheduled_at is not None:
            sets.append("scheduled_at = ?")
            params.append(scheduled_at)
        if platform_chapter_id is not None:
            sets.append("platform_chapter_id = ?")
            params.append(platform_chapter_id)
        if last_error is not None:
            sets.append("last_error = ?")
            params.append(last_error)
        if published_at is not None:
            sets.append("published_at = ?")
            params.append(published_at)
        if bump_attempts:
            sets.append("attempts = attempts + 1")
        params.append(record_id)
        with self.write_transaction() as conn:
            conn.execute(
                f"UPDATE publish_records SET {', '.join(sets)} WHERE id = ?",
                tuple(params),
            )

    def count_published_since(self, work_id: str, platform: str, since_iso: str) -> int:
        row = self.get_conn().execute(
            "SELECT COUNT(*) as cnt FROM publish_records "
            "WHERE work_id = ? AND platform = ? AND status = 'published' AND published_at >= ?",
            (work_id, platform, since_iso),
        ).fetchone()
        return row["cnt"] if row else 0

    def get_publish_schedule(self, work_id: str,
                             platform: str = "fanqie") -> Optional[str]:
        """读取连载时间表配置 JSON 原文；没配过返回 None。"""
        row = self.get_conn().execute(
            "SELECT config_json FROM publish_schedule WHERE work_id = ? AND platform = ?",
            (work_id, platform),
        ).fetchone()
        return row["config_json"] if row else None

    def set_publish_schedule(self, work_id: str, platform: str,
                             config_json: str) -> None:
        """写入连载时间表配置（UPSERT，每个 work+platform 一条）。"""
        from ..world_state_db import _now

        self.ensure_work(work_id)
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO publish_schedule (work_id, platform, config_json, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(work_id, platform) DO UPDATE SET "
                "config_json = excluded.config_json, updated_at = excluded.updated_at",
                (work_id, platform, config_json, _now()),
            )

    def get_last_published_at(self, work_id: str, platform: str) -> Optional[str]:
        row = self.get_conn().execute(
            "SELECT published_at FROM publish_records "
            "WHERE work_id = ? AND platform = ? AND status = 'published' AND published_at != '' "
            "ORDER BY published_at DESC LIMIT 1",
            (work_id, platform),
        ).fetchone()
        return row["published_at"] if row else None
