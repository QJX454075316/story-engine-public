"""大纲落盘时收编结构化字段中的未注册角色（spec §2）。

只解析大纲的结构化字段 characters_involved（不做全文文本抽取，
与申报制口径一致）。新名字注册为最小 major 档案（小传待补全）。
解析失败非致命：跳过并告警。
"""

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List

from ..core.logger import get_logger
from .tier import MAJOR

_logger = get_logger("character.outline_enroll")


def enroll_outline_characters(work_path: str, work_id: str, db, outline_doc) -> Dict[str, List[str]]:
    result: Dict[str, List[str]] = {"enrolled": [], "skipped": []}
    try:
        chapter_names: List[str] = []
        for chapter in outline_doc.iter_chapters():
            involved = (
                chapter.get("characters_involved")
                if isinstance(chapter, dict)
                else getattr(chapter, "characters_involved", None)
            )
            for name in involved or []:
                name = str(name).strip()
                if name and name not in chapter_names:
                    chapter_names.append(name)
        if not chapter_names:
            return result

        chars_path = Path(work_path) / "characters.json"
        characters: Dict[str, Any] = {}
        if chars_path.exists():
            loaded = json.loads(chars_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                characters = loaded
        existing = {
            str(v.get("name")) for v in characters.values()
            if isinstance(v, dict) and v.get("name")
        }
        dirty = False
        for name in chapter_names:
            if name in existing:
                result["skipped"].append(name)
                continue
            profile = {
                "name": name,
                "identity": "",
                "description": "来自大纲的角色，小传待补全",
                "tier": MAJOR,
                "origin": "outline",
                "bio_pending": True,
            }
            characters[f"char_{uuid.uuid4().hex[:8]}"] = profile
            existing.add(name)
            dirty = True
            result["enrolled"].append(name)
            try:
                if db is not None:
                    db.save_character_profile(work_id, name, profile)
            except Exception as e:
                _logger.error(f"outline_enroll: SQLite 保存失败（非致命）{name}: {e}")
        if dirty:
            from ..core.storage import _atomic_json_dump
            _atomic_json_dump(chars_path, characters, ensure_ascii=False, indent=2)
            _logger.info(f"outline_enroll: 收编大纲角色 {result['enrolled']}")
        return result
    except Exception as e:
        _logger.warning(f"outline_enroll: 大纲收编失败（非致命，跳过）: {e}")
        return result
