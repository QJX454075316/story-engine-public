"""Project state snapshot built from real workspace files."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List

from ..core.chapter_number import parse_chapter_number
from ..core.logger import get_logger as _get_logger

_logger = _get_logger("agent_os.state_snapshot")


@dataclass
class ProjectStateSnapshot:
    """Filesystem-backed project state used by Agent OS."""

    work_path: str = ""
    has_public_worldview: bool = False
    has_canon_os: bool = False
    has_roles: bool = False
    has_outline: bool = False
    has_timeline: bool = False
    has_chapters: bool = False
    chapter_count: int = 0
    next_chapter_id: int = 1
    asset_hashes: Dict[str, str] = field(default_factory=dict)
    dirty_or_incomplete_assets: List[str] = field(default_factory=list)

    @classmethod
    def from_work_path(cls, work_path: str | Path) -> "ProjectStateSnapshot":
        root = Path(work_path).expanduser()
        characters = _read_json(root / "characters.json", {})
        worldviews = _read_json(root / "worldviews.json", {})
        timelines = _read_json(root / "timelines.json", {})
        outline = _read_json(root / "outline.json", {})
        canon = _read_json(root / ".novel" / "canon_os.json", {})
        chapters = _read_chapters(root / "chapters")

        snapshot = cls(
            work_path=str(root),
            has_public_worldview=_has_content(worldviews),
            has_canon_os=_has_content(canon),
            has_roles=_has_content(characters),
            has_outline=_has_outline(outline),
            has_timeline=_has_timeline(timelines),
            has_chapters=bool(chapters),
            chapter_count=len(chapters),
            next_chapter_id=_next_chapter_id(chapters),
            asset_hashes={
                "characters": _stable_hash(characters),
                "worldviews": _stable_hash(worldviews),
                "timelines": _stable_hash(timelines),
                "outline": _stable_hash(outline),
                "canon_os": _stable_hash(canon),
                "chapters": _stable_hash(chapters),
            },
        )
        snapshot.dirty_or_incomplete_assets = snapshot._missing_assets()
        return snapshot

    @classmethod
    def from_context(cls, context: Dict[str, Any]) -> "ProjectStateSnapshot":
        work_path = context.get("work_path") or context.get("project_path")
        if work_path:
            try:
                return cls.from_work_path(work_path)
            except Exception as exc:
                _logger.debug(f"from_work_path failed for {work_path!r}, using context fallback: {exc}")

        chapters = context.get("chapters") or []
        worldviews = _decode_jsonish(context.get("worldview") or context.get("worldviewData"))
        characters = _decode_jsonish(context.get("roles") or context.get("characters"))
        timelines = _decode_jsonish(context.get("timeline") or context.get("timelineData"))
        outline = _decode_jsonish(context.get("outline") or context.get("outlineData"))
        canon = _decode_jsonish(context.get("canon_os") or context.get("canonOS"))
        return cls(
            work_path=str(work_path or ""),
            has_public_worldview=_has_content(worldviews),
            has_canon_os=_has_content(canon),
            has_roles=_has_content(characters),
            has_outline=_has_outline(outline),
            has_timeline=_has_timeline(timelines),
            has_chapters=isinstance(chapters, list) and bool(chapters),
            chapter_count=len(chapters) if isinstance(chapters, list) else 0,
            next_chapter_id=_next_chapter_id(chapters) if isinstance(chapters, list) else 1,
            asset_hashes={
                "characters": _stable_hash(characters),
                "worldviews": _stable_hash(worldviews),
                "timelines": _stable_hash(timelines),
                "outline": _stable_hash(outline),
                "canon_os": _stable_hash(canon),
                "chapters": _stable_hash(chapters),
            },
        )

    def changed_assets(self, other: "ProjectStateSnapshot") -> List[str]:
        keys = set(self.asset_hashes) | set(other.asset_hashes)
        return sorted(key for key in keys if self.asset_hashes.get(key) != other.asset_hashes.get(key))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "work_path": self.work_path,
            "has_public_worldview": self.has_public_worldview,
            "has_canon_os": self.has_canon_os,
            "has_roles": self.has_roles,
            "has_outline": self.has_outline,
            "has_timeline": self.has_timeline,
            "has_chapters": self.has_chapters,
            "chapter_count": self.chapter_count,
            "next_chapter_id": self.next_chapter_id,
            "dirty_or_incomplete_assets": list(self.dirty_or_incomplete_assets),
            "asset_hashes": dict(self.asset_hashes),
        }

    def _missing_assets(self) -> List[str]:
        missing = []
        if not self.has_public_worldview:
            missing.append("worldviews")
        if not self.has_roles:
            missing.append("characters")
        if not self.has_outline:
            missing.append("outline")
        if not self.has_timeline:
            missing.append("timelines")
        return missing


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        _logger.debug(f"read/parse JSON failed for {path}, using default: {exc}")
        return default


def _read_chapters(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    chapters = []
    for chapter_path in sorted(path.glob("*.json")):
        data = _read_json(chapter_path, {})
        if isinstance(data, dict):
            chapters.append(data)
    return chapters


def next_chapter_id_from_chapters(chapters: List[Dict[str, Any]]) -> int:
    """Return the smallest missing positive chapter order."""
    return _next_chapter_id(chapters)


def _next_chapter_id(chapters: List[Dict[str, Any]]) -> int:
    orders = sorted({
        order for idx, chapter in enumerate(chapters)
        if (order := _chapter_order(chapter, idx + 1)) > 0
    })
    expected = 1
    for order in orders:
        if order > expected:
            return expected
        if order == expected:
            expected += 1
    return expected


def _chapter_order(chapter: Dict[str, Any], fallback: int = 0) -> int:
    if not isinstance(chapter, dict):
        return fallback
    for key in ("order", "chapter_order", "chapterIndex", "chapter_id"):
        value = chapter.get(key)
        parsed = _parse_order(value)
        if parsed > 0:
            return parsed
    for key in ("title", "id"):
        parsed = _parse_order(chapter.get(key))
        if parsed > 0:
            return parsed
    return fallback


def _parse_order(value: Any) -> int:
    return parse_chapter_number(value)


def _decode_jsonish(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return {}
        try:
            return json.loads(text)
        except Exception as exc:
            _logger.debug(f"jsonish decode failed, returning raw text: {exc}")
            return text
    return value


def _has_content(value: Any) -> bool:
    value = _decode_jsonish(value)
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(_has_content(item) for item in value)
    if isinstance(value, dict):
        if not value:
            return False
        return any(_has_content(item) for item in value.values())
    return bool(value)


def _has_outline(value: Any) -> bool:
    value = _decode_jsonish(value)
    if isinstance(value, dict):
        # v2 嵌套：有实际章节才算存在（空 volumes 不算）
        if isinstance(value.get("volumes"), list):
            return any(
                _has_content(v.get("chapters"))
                for v in value["volumes"] if isinstance(v, dict)
            )
        if "items" in value:
            return _has_content(value.get("items"))
    return _has_content(value)


def _has_timeline(value: Any) -> bool:
    value = _decode_jsonish(value)
    if isinstance(value, dict):
        return any(_has_content(item) for item in value.values())
    return _has_content(value)


def _stable_hash(value: Any) -> str:
    payload = json.dumps(_json_safe(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes, bytearray)):
        return [_json_safe(item) for item in value]
    return value
