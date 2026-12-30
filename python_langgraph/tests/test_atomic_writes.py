"""Tests for atomic file write safety."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from python_langgraph.core.storage import write_file, read_file_safe, _atomic_json_dump


class AtomicWriteTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_write_file_creates_valid_json(self):
        p = Path(self.tmp_dir) / "test.json"
        data = {"key": "value", "nested": {"a": 1}}
        write_file(p, data)
        result = read_file_safe(p)
        self.assertEqual(result, data)

    def test_write_file_no_tmp_left_on_success(self):
        p = Path(self.tmp_dir) / "test.json"
        write_file(p, {"ok": True})
        tmp_files = list(Path(self.tmp_dir).glob("*.tmp"))
        self.assertEqual(len(tmp_files), 0)

    def test_write_file_overwrites_existing(self):
        p = Path(self.tmp_dir) / "test.json"
        write_file(p, {"version": 1})
        write_file(p, {"version": 2})
        result = read_file_safe(p)
        self.assertEqual(result["version"], 2)

    def test_write_file_creates_parent_dirs(self):
        p = Path(self.tmp_dir) / "deep" / "nested" / "test.json"
        write_file(p, {"deep": True})
        self.assertTrue(p.exists())

    def test_atomic_json_dump_with_kwargs(self):
        p = Path(self.tmp_dir) / "test.json"
        _atomic_json_dump(p, {"chinese": "你好"}, ensure_ascii=False, indent=2)
        with open(p, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("你好", content)
        self.assertIn("\n", content)  # indent=2 produces newlines

    def test_read_file_safe_returns_none_for_missing(self):
        p = Path(self.tmp_dir) / "nonexistent.json"
        self.assertIsNone(read_file_safe(p))

    def test_read_file_safe_returns_none_for_corrupt(self):
        p = Path(self.tmp_dir) / "corrupt.json"
        with open(p, "w") as f:
            f.write("not json {{{{")
        self.assertIsNone(read_file_safe(p))


if __name__ == "__main__":
    unittest.main()
