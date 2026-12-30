#!/usr/bin/env python3
"""v7.4 P5: workspace <-> SQLite chapter index reconciliation."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from python_langgraph.world.world_state_db import WorldStateDB
from python_langgraph import storage_sync


class _SyncWorkspaceMixin:
    """Temp workspace + isolated SQLite, shared by the sync test cases."""

    def setUp(self):
        self.work = tempfile.mkdtemp()
        (Path(self.work) / ".novel").mkdir(parents=True, exist_ok=True)
        (Path(self.work) / ".novel" / "meta.json").write_text(
            json.dumps({"id": "work_test", "title": "测试作品"}), encoding="utf-8"
        )
        self.chapters_dir = Path(self.work) / "chapters"
        self.chapters_dir.mkdir(parents=True, exist_ok=True)
        self.db = WorldStateDB(db_path=os.path.join(tempfile.mkdtemp(), "w.db"))

    def _inject_duplicate_record(self, order, title):
        """造一条重复 order 的旧数据，绕过 uq_chapter_records_work_order。

        唯一索引挡住了新的重复写入，但旧库里躺着的重复行还得被 sync_check 认出来、
        被 prune 收拾掉——只能直接 INSERT 到索引底下来还原那个现场。
        """
        self.db.ensure_work("work_test")
        conn = self.db.get_conn()
        conn.execute("DROP INDEX IF EXISTS uq_chapter_records_work_order")
        conn.execute(
            "INSERT INTO chapter_records (id, work_id, title, content_preview, summary,"
            " word_count, tension_before, tension_after, chapter_order, created_at)"
            " VALUES (?, ?, ?, '', '', 0, 50, 50, ?, ?)",
            (f"dup_{order}_{title}", "work_test", title, order, "2026-08-03T00:00:00"),
        )
        conn.commit()

    def _write_chapter(self, order, title, content="正文内容示例，足够长以通过检查。"):
        name = f"{str(order).zfill(3)}_{title}.json"
        (self.chapters_dir / name).write_text(
            json.dumps({"order": order, "title": title, "content": content,
                        "summary": f"{title}摘要"}, ensure_ascii=False),
            encoding="utf-8",
        )


class StorageSyncTest(_SyncWorkspaceMixin, unittest.TestCase):
    def test_sync_check_reports_missing_db_records(self):
        self._write_chapter(1, "第1章 开端")
        self._write_chapter(2, "第2章 追索")
        report = storage_sync.sync_check(self.work, db=self.db)
        self.assertEqual(report.workspace_chapters, 2)
        self.assertEqual(report.db_chapter_records, 0)
        self.assertEqual(report.missing_in_db, [1, 2])
        self.assertFalse(report.in_sync)

    def test_sync_repair_creates_records_and_reaches_sync(self):
        self._write_chapter(1, "第1章 开端")
        self._write_chapter(2, "第2章 追索")
        repair = storage_sync.sync_repair_chapters(self.work, db=self.db)
        self.assertEqual(repair.created, 2)
        self.assertEqual(repair.updated, 0)
        report = storage_sync.sync_check(self.work, db=self.db)
        self.assertTrue(report.in_sync)
        self.assertEqual(report.db_chapter_records, 2)

    def test_repair_is_idempotent_no_duplicate_records(self):
        self._write_chapter(1, "第1章 开端")
        storage_sync.sync_repair_chapters(self.work, db=self.db)
        second = storage_sync.sync_repair_chapters(self.work, db=self.db)
        self.assertEqual(second.created, 0)
        self.assertEqual(second.updated, 1)
        report = storage_sync.sync_check(self.work, db=self.db)
        self.assertEqual(report.db_chapter_records, 1)
        self.assertEqual(report.duplicate_db_orders, [])

    def test_sync_check_detects_duplicate_db_records(self):
        self._write_chapter(1, "第1章 开端")
        # Two rows at the same order simulate the old double-write bug (pre-index data).
        self._inject_duplicate_record(1, "第1章 开端")
        self._inject_duplicate_record(1, "第1章 开端 副本")
        report = storage_sync.sync_check(self.work, db=self.db)
        self.assertIn(1, report.duplicate_db_orders)
        self.assertFalse(report.in_sync)

    def test_missing_in_workspace(self):
        self._write_chapter(1, "第1章 开端")
        self.db.upsert_chapter_record("work_test", "第9章 幽灵", chapter_order=9)
        report = storage_sync.sync_check(self.work, db=self.db)
        self.assertIn(9, report.missing_in_workspace)

    def test_title_mismatch_flagged(self):
        self._write_chapter(1, "第1章 新标题")
        self.db.upsert_chapter_record("work_test", "第1章 旧标题", chapter_order=1)
        report = storage_sync.sync_check(self.work, db=self.db)
        self.assertIn(1, report.title_mismatches)

    def test_manifest_written_and_read(self):
        self._write_chapter(1, "第1章 开端")
        report = storage_sync.sync_check(self.work, db=self.db)
        storage_sync.write_manifest(self.work, report)
        manifest = storage_sync.read_manifest(self.work)
        self.assertEqual(manifest["schema_version"], "1.0")
        self.assertIn("last_sync_at", manifest)
        self.assertIn("workspace_revision", manifest)
        self.assertIn("chroma_revision", manifest)

    def test_chroma_probe_never_raises(self):
        probe = storage_sync.probe_chroma()
        self.assertIn("available", probe)
        self.assertIsInstance(probe["available"], bool)


class ChapterDeletionCascadeTest(_SyncWorkspaceMixin, unittest.TestCase):
    """P1 三层存储分叉：删章/回滚后重排序号，派生索引必须跟着收敛。"""

    def _delete_chapter_and_renumber(self, drop_order):
        """模拟 chapter:delete —— 删掉一章并把后面的章节整体前移一格。"""
        kept = []
        for path in sorted(self.chapters_dir.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            path.unlink()
            if int(data["order"]) != drop_order:
                kept.append(data)
        for index, data in enumerate(sorted(kept, key=lambda d: d["order"]), start=1):
            self._write_chapter(index, data["title"], data["content"])

    def test_prune_removes_stale_tail_record_after_deletion(self):
        for order, title in ((1, "第1章 开端"), (2, "第2章 追索"), (3, "第3章 收束")):
            self._write_chapter(order, title)
        storage_sync.sync_repair_chapters(self.work, db=self.db)

        self._delete_chapter_and_renumber(2)
        # 不 prune：第 3 条记录留在 order=3 上，SQLite 比 workspace 多一章。
        no_prune = storage_sync.sync_repair_chapters(self.work, db=self.db)
        self.assertEqual(no_prune.pruned, 0)
        self.assertIn(3, storage_sync.sync_check(self.work, db=self.db).missing_in_workspace)

        repair = storage_sync.sync_repair_chapters(self.work, db=self.db, prune=True)
        self.assertEqual(repair.pruned, 1)
        report = storage_sync.sync_check(self.work, db=self.db)
        self.assertTrue(report.in_sync)
        self.assertEqual(report.db_chapter_records, 2)

    def test_prune_titles_follow_workspace_after_renumber(self):
        for order, title in ((1, "第1章 开端"), (2, "第2章 追索"), (3, "第3章 收束")):
            self._write_chapter(order, title)
        storage_sync.sync_repair_chapters(self.work, db=self.db)

        self._delete_chapter_and_renumber(1)
        storage_sync.sync_repair_chapters(self.work, db=self.db, prune=True)

        titles = {
            int(r["chapter_order"]): r["title"]
            for r in self.db.get_chapters("work_test", limit=100)
        }
        # 删掉第 1 章后原第 2/3 章前移；索引不跟随就会整体错位一格。
        self.assertEqual(titles, {1: "第2章 追索", 2: "第3章 收束"})

    def test_prune_collapses_duplicate_orders(self):
        self._write_chapter(1, "第1章 开端")
        self._inject_duplicate_record(1, "第1章 开端")
        self._inject_duplicate_record(1, "第1章 开端 副本")
        self.assertIn(1, storage_sync.sync_check(self.work, db=self.db).duplicate_db_orders)

        pruned = self.db.prune_chapter_records("work_test", [1])
        self.assertEqual(pruned, 1)
        self.assertEqual(storage_sync.sync_check(self.work, db=self.db).duplicate_db_orders, [])

    def test_removed_chapter_memories_deleted(self):
        self._write_chapter(1, "第1章 开端")

        class FakeMemory:
            def __init__(self):
                self.calls = []

            def delete_by_chapter(self, work_id, chapter_id):
                self.calls.append((work_id, chapter_id))
                return 2

        memory = FakeMemory()
        repair = storage_sync.sync_repair_chapters(
            self.work, db=self.db, prune=True,
            removed_chapter_ids=["ch_deleted"], memory=memory,
        )
        self.assertEqual(memory.calls, [("work_test", "ch_deleted")])
        self.assertEqual(repair.memories_deleted, 2)

    def test_broken_chroma_never_fails_the_repair(self):
        self._write_chapter(1, "第1章 开端")

        class ExplodingMemory:
            def delete_by_chapter(self, work_id, chapter_id):
                raise RuntimeError("chroma down")

        repair = storage_sync.sync_repair_chapters(
            self.work, db=self.db, prune=True,
            removed_chapter_ids=["ch_x"], memory=ExplodingMemory(),
        )
        self.assertEqual(repair.memories_deleted, 0)
        self.assertEqual(repair.created, 1)
        self.assertTrue(any("向量记忆清理跳过" in d for d in repair.details))

    def test_run_sync_repair_writes_manifest(self):
        self._write_chapter(1, "第1章 开端")
        result = storage_sync.run_sync_repair(self.work, db=self.db)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["report"]["in_sync"])
        self.assertIsNotNone(storage_sync.read_manifest(self.work))


if __name__ == "__main__":
    unittest.main()
