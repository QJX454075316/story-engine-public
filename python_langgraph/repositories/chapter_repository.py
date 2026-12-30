"""Chapter file and DB persistence boundary."""

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.chapter_number import parse_chapter_number


@dataclass
class ChapterPersistResult:
    success: bool
    chapter_id: str = ""
    chapter_order: int = 0
    file_path: str = ""
    db_record_id: str = ""
    created: bool = False
    updated: bool = False
    issues: List[Dict[str, Any]] = field(default_factory=list)


class ChapterRepository:
    """Persist generated chapters to the workspace and WorldStateDB once."""

    def __init__(self, world_state_db=None):
        self.world_state_db = world_state_db

    def save_generated_chapter(
        self,
        work_path: str,
        work_id: str,
        content: str,
        extra_data: Optional[Dict[str, Any]] = None,
    ) -> ChapterPersistResult:
        extra_data = extra_data or {}
        from ..core.storage import work_write_lock

        # "扫目录挑下一个空闲序号，再写文件"是读改写：两个并发调用会挑到同一个
        # 序号，后写的直接盖掉前一章。整段放进该作品的进程内写锁里。
        try:
            with work_write_lock(work_path):
                return self._save_generated_chapter_locked(work_path, work_id, content, extra_data)
        except Exception as exc:
            return ChapterPersistResult(
                success=False,
                issues=[{"code": "chapter_file_persist_failed", "message": str(exc), "severity": "error"}],
            )

    def _save_generated_chapter_locked(
        self,
        work_path: str,
        work_id: str,
        content: str,
        extra_data: Dict[str, Any],
    ) -> ChapterPersistResult:
        try:
            work_dir = Path(work_path)
            chapters_dir = work_dir / "chapters"
            chapters_dir.mkdir(parents=True, exist_ok=True)
            clean_content = self._extract_json(content)
            existing_chapters = self._load_chapter_file_index(chapters_dir)
            requested_order = self._parse_chapter_order(
                extra_data.get("chapter_id") or extra_data.get("chapter_order") or extra_data.get("order")
            )
            chapter_order = requested_order or self._next_available_chapter_order(existing_chapters)
            existing = next(
                (item for item in existing_chapters if item.get("order") == chapter_order),
                None,
            )
            existing_data = (existing.get("data") or {}) if existing else {}
            chapter_id = (
                existing_data.get("id")
                if existing else ""
            ) or f"chapter_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}"
            chapter_title = extra_data.get("chapter_title") or existing_data.get("title") or f"第{chapter_order}章"
            chapter_content = clean_content
            chapter_summary = extra_data.get("summary", "")

            parsed = self._parse_chapter_payload(clean_content)
            if parsed:
                chapter_title = parsed.get("title", chapter_title)
                chapter_content = parsed.get("content", chapter_content)
                chapter_summary = chapter_summary or parsed.get("summary", "")
            if requested_order and self._parse_chapter_order(chapter_title) not in (0, chapter_order):
                chapter_title = self._normalize_chapter_title_order(chapter_title, chapter_order)
            chapter_content = self._chapter_content_with_title(chapter_title, chapter_content)

            chapter_file = existing.get("path") if existing else chapters_dir / f"{chapter_id}.json"
            now = datetime.now().isoformat()
            chapter_data = {
                "id": chapter_id,
                "title": chapter_title,
                "content": chapter_content,
                "summary": chapter_summary,
                "volume": existing_data.get("volume") or "第一卷",
                "order": chapter_order,
                "outline_item_index": extra_data.get("_outline_item_index", existing_data.get("outline_item_index", -1)),
                "timeline_event_ids": extra_data.get("_timeline_event_ids", existing_data.get("timeline_event_ids", [])),
                "open_threads": extra_data.get("open_threads", existing_data.get("open_threads", {})),
                "createdAt": existing_data.get("createdAt") or now,
                "updatedAt": now,
            }
            self._write_chapter_file(chapter_file, chapter_data)

            result = ChapterPersistResult(
                success=True,
                chapter_id=chapter_id,
                chapter_order=chapter_order,
                file_path=str(chapter_file),
                created=not bool(existing),
                updated=bool(existing),
            )
            if self.world_state_db:
                try:
                    result.db_record_id = self.world_state_db.upsert_chapter_record(
                        work_id=work_id,
                        title=chapter_title,
                        summary=chapter_summary,
                        content_preview=chapter_content[:500] if chapter_content else "",
                        word_count=int(extra_data.get("word_count") or len(chapter_content or "")),
                        chapter_order=chapter_order,
                    )
                except Exception as exc:
                    result.issues.append({
                        "code": "chapter_db_upsert_failed",
                        "message": str(exc),
                        "severity": "error",
                    })
            return result
        except Exception as exc:
            return ChapterPersistResult(
                success=False,
                issues=[{"code": "chapter_file_persist_failed", "message": str(exc), "severity": "error"}],
            )

    @staticmethod
    def _write_chapter_file(chapter_file: Path, chapter_data: Dict[str, Any]) -> None:
        """原子写：这是全项目最热的写路径，写到一半崩溃会让整章变成不可解析的残文件。"""
        from ..core.storage import write_file

        write_file(Path(chapter_file), chapter_data)

    @staticmethod
    def _extract_json(content: str) -> str:
        text = str(content or "")
        json_match = re.search(r'```json\s*([\s\S]*?)\s*```', text)
        if json_match:
            return json_match.group(1).strip()
        json_match = re.search(r'```\s*([\s\S]*?)\s*```', text)
        if json_match:
            return json_match.group(1).strip()
        return text.strip()

    @staticmethod
    def _parse_chapter_payload(clean_content: str) -> Dict[str, Any]:
        try:
            if clean_content.startswith("{"):
                parsed = json.loads(clean_content)
                return parsed if isinstance(parsed, dict) else {}
            if clean_content.startswith("["):
                parsed = json.loads(clean_content)
                first = parsed[0] if isinstance(parsed, list) and parsed else {}
                return first if isinstance(first, dict) else {"content": str(first)}
        except Exception:
            return {}
        return {}

    @classmethod
    def _load_chapter_file_index(cls, chapters_dir: Path) -> List[Dict[str, Any]]:
        index = []
        for path in sorted(chapters_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
            if not isinstance(data, dict):
                data = {}
            index.append({
                "path": path,
                "data": data,
                "order": cls._chapter_order_from_data(data, len(index) + 1),
            })
        return index

    @classmethod
    def _next_available_chapter_order(cls, existing_chapters: List[Dict[str, Any]]) -> int:
        orders = sorted({
            int(item.get("order") or 0)
            for item in existing_chapters
            if int(item.get("order") or 0) > 0
        })
        expected = 1
        for order in orders:
            if order > expected:
                return expected
            if order == expected:
                expected += 1
        return expected

    @classmethod
    def _chapter_order_from_data(cls, data: Dict[str, Any], fallback: int = 0) -> int:
        if not isinstance(data, dict):
            return fallback
        for key in ("order", "chapter_order", "chapterIndex", "chapter_id"):
            parsed = cls._parse_chapter_order(data.get(key))
            if parsed > 0:
                return parsed
        for key in ("title", "id"):
            parsed = cls._parse_chapter_order(data.get(key))
            if parsed > 0:
                return parsed
        return fallback

    @staticmethod
    def _parse_chapter_order(value: Any) -> int:
        return parse_chapter_number(value)

    @staticmethod
    def _normalize_chapter_title_order(title: str, chapter_order: int) -> str:
        title = str(title or "").strip()
        if not title:
            return f"第{chapter_order}章"
        normalized = re.sub(
            r"^第\s*[一二两三四五六七八九十百千零〇\d]+\s*章",
            f"第{chapter_order}章",
            title,
            count=1,
        ).strip()
        return normalized or f"第{chapter_order}章"

    @staticmethod
    def _chapter_content_with_title(chapter_title: str, chapter_content: str) -> str:
        try:
            from ..core.storage import chapter_content_with_title
            return chapter_content_with_title(chapter_title, chapter_content)
        except Exception:
            if chapter_title and chapter_content:
                first_line = str(chapter_content).lstrip().splitlines()[0].strip().lstrip("#").strip()
                if first_line != chapter_title:
                    return f"{chapter_title}\n\n{chapter_content}"
            return chapter_content
