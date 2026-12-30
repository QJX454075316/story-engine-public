"""workspace 落盘安全性回归测试。

防的是 2026-08-03 审查发现的三条数据丢失路径：
1. save_work_to_folder 先删光 chapters/*.json 再重写——中途崩溃即全书丢失
2. load_chapters 静默跳过损坏文件 → 下一次保存把它永久删除
3. merge_save_json 读失败后用 {} 覆盖 characters/worldviews/timelines.json
"""

import json
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from python_langgraph.core import storage
from python_langgraph.core.storage import (
    init_work_folder,
    load_work_from_folder,
    save_chapter,
    save_work_to_folder,
    work_write_lock,
)


def _chapter(order, title, content="正文"):
    return {"id": f"ch{order}", "order": order, "title": title, "content": content}


class SaveWorkChaptersTest(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.work_path = str(Path(self._tmp.name) / "book")
        init_work_folder(self.work_path, "测试作品", "玄幻")

    def tearDown(self):
        self._tmp.cleanup()

    def _chapter_files(self):
        return sorted(p.name for p in (Path(self.work_path) / "chapters").glob("*.json"))

    def test_existing_chapters_survive_a_crash_mid_save(self):
        """写入过程中抛异常时，旧章节必须还在盘上。"""
        work = {"id": "w1", "title": "测试作品", "chapters": [_chapter(1, "第一章"), _chapter(2, "第二章")]}
        save_work_to_folder(work, self.work_path)
        self.assertEqual(len(self._chapter_files()), 2)

        # 模拟第二章写入时崩溃
        real_save = save_chapter
        calls = {"n": 0}

        def exploding_save(work_path, chapter):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("disk full")
            return real_save(work_path, chapter)

        work["chapters"] = [_chapter(1, "第一章改"), _chapter(2, "第二章改")]
        with patch("python_langgraph.core.storage.save_chapter", side_effect=exploding_save):
            with self.assertRaises(OSError):
                save_work_to_folder(work, self.work_path)

        # 崩溃后目录不能是空的——旧稿必须仍可加载
        loaded = load_work_from_folder(self.work_path)
        self.assertIsNotNone(loaded)
        self.assertGreaterEqual(len(loaded["chapters"]), 2)

    def test_renamed_chapter_drops_its_stale_file(self):
        """改标题后旧文件名要清掉，不能留下重复章节。"""
        save_work_to_folder({"id": "w1", "chapters": [_chapter(1, "旧标题")]}, self.work_path)
        self.assertEqual(self._chapter_files(), ["001_旧标题.json"])

        save_work_to_folder({"id": "w1", "chapters": [_chapter(1, "新标题")]}, self.work_path)
        self.assertEqual(self._chapter_files(), ["001_新标题.json"])

    def test_unreadable_chapter_file_is_never_deleted(self):
        """损坏的章节文件在加载时被跳过，但保存时绝不能顺手删掉它。"""
        save_work_to_folder({"id": "w1", "chapters": [_chapter(1, "第一章"), _chapter(2, "第二章")]}, self.work_path)
        broken = Path(self.work_path) / "chapters" / "002_第二章.json"
        broken.write_text("{ 截断的 json", encoding="utf-8")

        loaded = load_work_from_folder(self.work_path)
        self.assertEqual(len(loaded["chapters"]), 1)  # 损坏的那章读不出来

        # 用读到的（缺一章的）内容保存回去——损坏文件必须原地保留
        save_work_to_folder(loaded, self.work_path)
        self.assertTrue(broken.exists(), "损坏的章节文件被静默删除了，用户数据不可恢复")


class MergeSaveJsonTest(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.work_path = str(Path(self._tmp.name) / "book")
        init_work_folder(self.work_path, "测试作品", "玄幻")

    def tearDown(self):
        self._tmp.cleanup()

    def test_unreadable_characters_file_is_not_overwritten(self):
        """characters.json 读不出来时，绝不能被 {} 覆盖。"""
        characters_path = Path(self.work_path) / "characters.json"
        raw = '{ "c1": {"name": "张三"}, 截断'
        characters_path.write_text(raw, encoding="utf-8")

        # work 里没有 characters（因为加载时读失败了）
        save_work_to_folder({"id": "w1", "title": "测试作品", "characters": {}}, self.work_path)

        self.assertEqual(characters_path.read_text(encoding="utf-8"), raw)

    def test_readable_existing_data_is_still_preserved(self):
        """原有的保留语义不变：新数据为空时保留旧数据。"""
        characters_path = Path(self.work_path) / "characters.json"
        characters_path.write_text(json.dumps({"c1": {"name": "张三"}}, ensure_ascii=False), encoding="utf-8")

        save_work_to_folder({"id": "w1", "title": "测试作品", "characters": {}}, self.work_path)

        self.assertEqual(json.loads(characters_path.read_text(encoding="utf-8")), {"c1": {"name": "张三"}})

    def test_unreadable_outline_is_not_overwritten(self):
        outline_path = Path(self.work_path) / "outline.json"
        raw = '{"items": [{"title": "第一章"}] 截断'
        outline_path.write_text(raw, encoding="utf-8")

        save_work_to_folder({"id": "w1", "title": "测试作品", "outline": None}, self.work_path)

        self.assertEqual(outline_path.read_text(encoding="utf-8"), raw)


class WorkWriteLockTest(unittest.TestCase):
    """P1：HTTP 线程与 WS 协程同进程写同一作品，整次保存必须串行。"""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.work_path = str(Path(self._tmp.name) / "book")
        init_work_folder(self.work_path, "测试作品", "玄幻")

    def tearDown(self):
        self._tmp.cleanup()

    def test_same_path_shares_one_lock(self):
        nested = str(Path(self.work_path) / "sub" / "..")
        self.assertIs(work_write_lock(self.work_path), work_write_lock(nested))

    def test_different_paths_get_different_locks(self):
        other = str(Path(self._tmp.name) / "book2")
        self.assertIsNot(work_write_lock(self.work_path), work_write_lock(other))

    def test_lock_is_reentrant_for_nested_writes(self):
        # save_work_to_folder 内部会调 save_chapter，同一线程再取一次锁不能死锁。
        with work_write_lock(self.work_path):
            save_work_to_folder(
                {"id": "w1", "title": "测试作品", "chapters": [_chapter(1, "第一章")]},
                self.work_path,
            )
        self.assertEqual(len(load_work_from_folder(self.work_path)["chapters"]), 1)

    def test_concurrent_saves_never_interleave(self):
        """两个线程各自整本保存，落盘结果必须是其中一次的完整快照，不能是拼盘。"""
        done = []
        barrier = threading.Barrier(2)
        original = storage._atomic_json_dump

        def slow_dump(path, data, **kwargs):
            # 拉长写窗口；没有锁时两个线程必然交错出混合的章节目录。
            if Path(path).parent.name == "chapters":
                time.sleep(0.02)
            return original(path, data, **kwargs)

        def save(titles):
            barrier.wait()
            save_work_to_folder(
                {
                    "id": "w1",
                    "title": "测试作品",
                    "chapters": [_chapter(i + 1, t) for i, t in enumerate(titles)],
                },
                self.work_path,
            )
            done.append(titles)

        with patch.object(storage, "_atomic_json_dump", side_effect=slow_dump):
            threads = [
                threading.Thread(target=save, args=(["甲一", "甲二", "甲三"],)),
                threading.Thread(target=save, args=(["乙一", "乙二", "乙三"],)),
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(len(done), 2)
        titles = [c["title"] for c in load_work_from_folder(self.work_path)["chapters"]]
        self.assertIn(titles, (["甲一", "甲二", "甲三"], ["乙一", "乙二", "乙三"]))


if __name__ == "__main__":
    unittest.main()
