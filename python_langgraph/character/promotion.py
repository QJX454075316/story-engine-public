"""次要角色升格（spec §5）与手动 tier 调整。

升格：LLM 小传补全 → 合并档案 → tier=major。失败 tier 不变并返回错误。
bio_pending 的 major（大纲收编/空壳小传）同样走这条补全路径。
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ..core.logger import get_logger
from .tier import MAJOR, MINOR, mark_bio_status, normalize_tier

_logger = get_logger("character.promotion")

_PROMOTE_SYSTEM = (
    "你是小说角色设定编辑。请为一名已有的次要角色补全完整人物小传，升格为主要角色。"
    "必须返回单个 JSON 对象（不是数组），包含 name、identity、age、gender、occupation、"
    "background、personality、abilities、goals、flaws、speech_style、appearance 字段。"
    "name 必须保持原名不变。只输出 JSON。"
)


def _load_characters(work_path: str) -> Tuple[Path, Dict[str, Any]]:
    chars_path = Path(work_path) / "characters.json"
    characters: Dict[str, Any] = {}
    if chars_path.exists():
        loaded = json.loads(chars_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            characters = loaded
    return chars_path, characters


def _find_by_name(characters: Dict[str, Any], name: str) -> Optional[str]:
    for char_id, info in characters.items():
        if isinstance(info, dict) and str(info.get("name")) == name:
            return char_id
    return None


def _save(chars_path: Path, characters: Dict[str, Any], db, work_id: str, name: str, profile: Dict[str, Any]) -> None:
    from ..core.storage import _atomic_json_dump
    _atomic_json_dump(chars_path, characters, ensure_ascii=False, indent=2)
    try:
        if db is not None:
            db.save_character_profile(work_id, name, profile)
    except Exception as e:
        _logger.error(f"promotion: SQLite 保存失败（非致命）{name}: {e}")


async def promote_character(work_path: str, work_id: str, db, name: str, async_llm_fn) -> Dict[str, Any]:
    if not work_path or not name:
        return {"error": "workPath 和 name 必填"}
    try:
        chars_path, characters = _load_characters(work_path)
    except Exception as e:
        return {"error": f"characters.json 读取失败: {e}"}
    char_id = _find_by_name(characters, name)
    if char_id is None:
        return {"error": f"角色不存在：{name}"}
    profile = characters[char_id]
    if normalize_tier(profile) == MAJOR and not profile.get("bio_pending"):
        return {"status": "ok", "already_major": True, "character": profile}
    if async_llm_fn is None:
        return {"error": "升格需要模型配置（小传补全）"}
    user_prompt = (
        "现有次要角色档案：\n"
        + json.dumps(profile, ensure_ascii=False, indent=2)
        + "\n\n请补全其完整小传。"
    )
    try:
        response = await async_llm_fn(_PROMOTE_SYSTEM, user_prompt)
        bio = _extract_json_object(str(response or ""))
        if not bio:
            return {"error": "升格失败：小传生成结果无法解析，tier 未变更"}
    except Exception as e:
        return {"error": f"升格失败：小传生成异常（{e}），tier 未变更"}
    merged = {**profile, **bio}
    merged["name"] = profile.get("name", name)  # 原名不可被 LLM 改掉
    merged["tier"] = MAJOR
    mark_bio_status(merged)
    characters[char_id] = merged
    _save(chars_path, characters, db, work_id, name, merged)
    _logger.info(f"promotion: {name} 升格为主要角色")
    return {"status": "ok", "character": merged}


def update_character_tier(work_path: str, work_id: str, db, name: str, tier: str) -> Dict[str, Any]:
    if tier not in (MAJOR, MINOR):
        return {"error": f"非法 tier：{tier}（仅支持 major/minor）"}
    if not work_path or not name:
        return {"error": "workPath 和 name 必填"}
    try:
        chars_path, characters = _load_characters(work_path)
    except Exception as e:
        return {"error": f"characters.json 读取失败: {e}"}
    char_id = _find_by_name(characters, name)
    if char_id is None:
        return {"error": f"角色不存在：{name}"}
    characters[char_id]["tier"] = tier
    if tier == MAJOR:
        mark_bio_status(characters[char_id])
    else:
        characters[char_id].pop("bio_pending", None)
    _save(chars_path, characters, db, work_id, name, characters[char_id])
    return {"status": "ok", "character": characters[char_id]}


def _extract_json_object(text: str) -> Dict[str, Any]:
    text = text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        text = match.group(1).strip()
    try:
        data = json.loads(text)
    except Exception:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            return {}
        try:
            data = json.loads(text[start:end + 1])
        except Exception:
            return {}
    return data if isinstance(data, dict) else {}
