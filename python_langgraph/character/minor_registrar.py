"""写作期次要角色申报登记（spec §3）。

writer 在结构化输出 new_minor_characters 中申报的功能性路人：
每章上限 3 个（超限截断并告警）；与现有 major/minor 同名去重
（minor 记一次出场，major 跳过）；落 characters.json + SQLite。

另外做正文出场补记（spec §5）：roster 已列的 minor 被复用时 writer
不再申报，故对正文做已注册 minor 名字的子串匹配（沿用
timeline_validator 的匹配口径）补记 appearances——否则"出场 ≥2 章
建议升格"几乎无法触发。
"""

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List

from ..core.logger import get_logger
from .tier import (
    MINOR_PER_CHAPTER_LIMIT,
    is_minor,
    make_minor_profile,
    promotion_candidates,
    record_appearance,
)

_logger = get_logger("character.minor_registrar")


def register_minor_characters(
    work_path: str,
    work_id: str,
    db,
    declarations: List[Dict[str, Any]],
    chapter_id: Any,
    chapter_text: str = "",
) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "registered": [], "appeared": [], "skipped_existing_major": [],
        "truncated": [], "promotion_suggestions": [], "text_appearances": [],
    }
    declarations = [d for d in (declarations or []) if isinstance(d, dict) and d.get("name")]
    chars_path = Path(work_path) / "characters.json"
    characters: Dict[str, Any] = {}
    if chars_path.exists():
        try:
            loaded = json.loads(chars_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                characters = loaded
        except Exception as e:
            _logger.error(f"minor_registrar: characters.json 解析失败，跳过登记: {e}")
            return result

    by_name = {
        str(info.get("name")): info
        for info in characters.values()
        if isinstance(info, dict) and info.get("name")
    }
    dirty = False

    # Pass 1: resolve against existing roster first. Re-appearances of an
    # already-registered minor (and skips of existing major) must not consume
    # the per-chapter "new minor" quota — only genuinely new names do.
    new_declarations: List[Dict[str, Any]] = []
    for decl in declarations:
        name = str(decl["name"]).strip()
        existing = by_name.get(name)
        if existing is not None:
            if is_minor(existing):
                if record_appearance(existing, chapter_id):
                    dirty = True
                result["appeared"].append(name)
                _save_profile(db, work_id, name, existing)
            else:
                result["skipped_existing_major"].append(name)
            continue
        new_declarations.append(decl)

    # Pass 2: apply the new-minor-per-chapter cap only to declarations that
    # are actually new (not to re-appearances or major-skips resolved above).
    if len(new_declarations) > MINOR_PER_CHAPTER_LIMIT:
        result["truncated"] = [str(d["name"]) for d in new_declarations[MINOR_PER_CHAPTER_LIMIT:]]
        _logger.warning(
            f"minor_registrar: 第{chapter_id}章申报超限，截断 {result['truncated']}"
        )
        new_declarations = new_declarations[:MINOR_PER_CHAPTER_LIMIT]

    for decl in new_declarations:
        name = str(decl["name"]).strip()
        existing = by_name.get(name)
        if existing is not None:
            # Duplicate name within the same batch of new declarations
            # (first occurrence already registered it above).
            if is_minor(existing):
                if record_appearance(existing, chapter_id):
                    dirty = True
                result["appeared"].append(name)
                _save_profile(db, work_id, name, existing)
            continue
        profile = make_minor_profile(
            name,
            role_tag=str(decl.get("role_tag") or "").strip(),
            description=str(decl.get("description") or "").strip(),
            first_chapter=chapter_id,
        )
        char_id = f"char_{uuid.uuid4().hex[:8]}"
        characters[char_id] = profile
        by_name[name] = profile
        dirty = True
        result["registered"].append({"name": name, "role_tag": profile["role_tag"]})
        _save_profile(db, work_id, name, profile)

    # Pass 3: 正文出场补记。record_appearance 按 chapter_id 去重，天然跳过
    # 本章已申报/新注册的名字；只对既有 minor 生效，major 不受影响。
    if chapter_text:
        for name, info in by_name.items():
            if not is_minor(info) or name not in chapter_text:
                continue
            if record_appearance(info, chapter_id):
                dirty = True
                result["text_appearances"].append(name)
                _save_profile(db, work_id, name, info)

    if dirty:
        from ..core.storage import _atomic_json_dump
        _atomic_json_dump(chars_path, characters, ensure_ascii=False, indent=2)
    result["promotion_suggestions"] = promotion_candidates(characters)
    return result


def _save_profile(db, work_id: str, name: str, profile: Dict[str, Any]) -> None:
    try:
        if db is not None:
            db.save_character_profile(work_id, name, profile)
    except Exception as e:
        _logger.error(f"minor_registrar: SQLite 保存失败（非致命）{name}: {e}")
