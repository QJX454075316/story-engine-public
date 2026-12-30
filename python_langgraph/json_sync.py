"""
JSON Sync Layer — write-through cache from SQLite to JSON files.
Ensures the Electron frontend always has up-to-date JSON files
while SQLite remains the primary source of truth.
"""

import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Any
from .core.logger import get_logger as _get_logger
_logger = _get_logger("json_sync")



class JSONSyncLayer:
    """Writes JSON files from SQLite on every state change."""

    def __init__(self, db, work_path: str):
        """
        Args:
            db: WorldStateDB instance
            work_path: Path to the work folder (where JSON files are stored)
        """
        self.db = db
        self.work_path = Path(work_path)
        self.chapters_dir = self.work_path / "chapters"

    def _ensure_dirs(self) -> None:
        self.chapters_dir.mkdir(parents=True, exist_ok=True)

    # ================================================================
    # Character sync
    # ================================================================
    # 注意：不存在 SQLite → characters.json 的反向同步。characters.json
    # 以 char_id 为键、是唯一真相源；SQLite character_profiles 以 name 为键、
    # 仅作镜像。曾有的 sync_characters 会把文件键破坏性重写为 name，已删除。

    def import_characters(self, work_id: str) -> int:
        """characters.json → SQLite character_profiles. Returns count imported."""
        chars_path = self.work_path / "characters.json"
        if not chars_path.exists():
            return 0
        with open(chars_path, "r", encoding="utf-8") as f:
            chars_dict = json.load(f)
        count = 0
        if isinstance(chars_dict, dict):
            for name, data in chars_dict.items():
                profile = data if isinstance(data, dict) else {"raw": str(data)}
                self.db.save_character_profile(work_id, name, profile)
                count += 1
        return count

    # ================================================================
    # Worldview sync
    # ================================================================

    def sync_worldview(self, work_id: str) -> bool:
        """SQLite worldview_snapshots → worldviews.json"""
        latest = self.db.get_worldview(work_id)
        self._ensure_dirs()
        wv_path = self.work_path / "worldviews.json"
        if latest:
            with open(wv_path, "w", encoding="utf-8") as f:
                json.dump(latest["worldview_data"], f, ensure_ascii=False, indent=2)
        return True

    def import_worldview(self, work_id: str) -> bool:
        """worldviews.json → SQLite worldview_snapshots"""
        wv_path = self.work_path / "worldviews.json"
        if not wv_path.exists():
            return False
        with open(wv_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.db.save_worldview(work_id, data)
        return True

    # ================================================================
    # Timeline sync
    # ================================================================

    def sync_timeline(self, work_id: str) -> bool:
        """SQLite timeline_snapshots → timelines.json"""
        latest = self.db.get_timeline(work_id)
        self._ensure_dirs()
        tl_path = self.work_path / "timelines.json"
        if latest:
            with open(tl_path, "w", encoding="utf-8") as f:
                json.dump(latest["timeline_data"], f, ensure_ascii=False, indent=2)
        return True

    def import_timeline(self, work_id: str) -> bool:
        """timelines.json → SQLite timeline_snapshots"""
        tl_path = self.work_path / "timelines.json"
        if not tl_path.exists():
            return False
        with open(tl_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.db.save_timeline(work_id, data)
        return True

    # ================================================================
    # Outline sync
    # ================================================================

    def sync_outline(self, work_id: str) -> bool:
        """SQLite outline_snapshots → outline.json"""
        latest = self.db.get_outline(work_id)
        self._ensure_dirs()
        ol_path = self.work_path / "outline.json"
        if latest:
            with open(ol_path, "w", encoding="utf-8") as f:
                json.dump(latest["outline_data"], f, ensure_ascii=False, indent=2)
        return True

    def import_outline(self, work_id: str) -> bool:
        """outline.json → SQLite outline_snapshots"""
        ol_path = self.work_path / "outline.json"
        if not ol_path.exists():
            return False
        with open(ol_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.db.save_outline(work_id, data)
        return True

    # ================================================================
    # Chapter sync
    # ================================================================

    # 注意：不存在 SQLite → chapters/*.json 的反向同步。正文的唯一真相源是文件；
    # chapter_records.content_preview 入库时被截成 500 字，当 content 写回去就是
    # 一次性截断全书。曾有的 sync_chapter / sync_all_chapters 已删除，只保留下面
    # 这条由调用方显式提供全文的路径。

    def sync_chapter_with_content(self, work_id: str, chapter_order: int, content: str) -> bool:
        """Write chapter with full content to JSON (use when content is available)."""
        self._ensure_dirs()
        ch_path = self.chapters_dir / f"{chapter_order}.json"
        chapters = self.db.get_chapters(work_id, limit=100)
        target = None
        for ch in chapters:
            if ch.get("chapter_order") == chapter_order:
                target = ch
                break
        ch_data = {
            "id": target.get("id", "") if target else "",
            "title": target.get("title", "") if target else "",
            "content": content,
            "summary": target.get("summary", "") if target else "",
            "order": chapter_order,
            "word_count": len(content) if content else 0,
            "tension_before": target.get("tension_before", 50) if target else 50,
            "tension_after": target.get("tension_after", 50) if target else 50,
            "created_at": target.get("created_at", "") if target else "",
        }
        with open(ch_path, "w", encoding="utf-8") as f:
            json.dump(ch_data, f, ensure_ascii=False, indent=2)
        return True

    def import_chapters(self, work_id: str) -> int:
        """chapters/*.json → SQLite chapter_records. Returns count imported."""
        if not self.chapters_dir.exists():
            return 0
        count = 0
        for ch_file in sorted(self.chapters_dir.glob("*.json")):
            try:
                with open(ch_file, "r", encoding="utf-8") as f:
                    ch = json.load(f)
                # upsert：导入是可重跑的，纯 INSERT 会让每跑一次全书翻一倍。
                self.db.upsert_chapter_record(
                    work_id=work_id,
                    title=ch.get("title", ""),
                    summary=ch.get("summary", ""),
                    content_preview=ch.get("content", "")[:500] if ch.get("content") else "",
                    word_count=ch.get("word_count", len(ch.get("content", ""))),
                    chapter_order=ch.get("order", 0),
                )
                count += 1
            except Exception as e:
                _logger.error(f"import chapter {ch_file} error: {e}")
        return count

    # ================================================================
    # Full sync
    # ================================================================

    def sync_all(self, work_id: str) -> dict:
        """Full sync: SQLite → JSON files.

        只覆盖以 SQLite 为真相源的三份文档。characters.json 与 chapters/*.json
        的真相源是文件本身，反向写回会破坏它们（见上面两处说明）。
        """
        result = {
            "worldview": self.sync_worldview(work_id),
            "timeline": self.sync_timeline(work_id),
            "outline": self.sync_outline(work_id),
        }
        _logger.info(f"Full sync complete: {result}")
        return result

    def import_from_json(self, work_id: str) -> dict:
        """Import all JSON files → SQLite. Non-destructive. Returns counts."""
        result = {
            "characters": self.import_characters(work_id),
            "worldview": self.import_worldview(work_id),
            "timeline": self.import_timeline(work_id),
            "outline": self.import_outline(work_id),
            "chapters": self.import_chapters(work_id),
        }
        _logger.info(f"Import complete: {result}")
        return result
