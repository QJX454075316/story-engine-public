"""角色分级（tier）语义唯一真相源。

tier 取值 "major" / "minor"。存量角色档案无 tier 字段视为 major；
遗留 V2.1 生命周期体系的 S/A/B/C/D/E 值同样归一化为 major——
只有字面 "minor" 才是次要角色。
"""

from typing import Any, Dict, List, Optional, Set

MAJOR = "major"
MINOR = "minor"

# 每章新增 minor 申报上限（spec §3/§7）
MINOR_PER_CHAPTER_LIMIT = 3

# 规划期每章新增 major 上限（闸 1）。写手申报路径早有 MINOR_PER_CHAPTER_LIMIT，
# 而 major_creator 曾对每个缺失岗位都生成——test11 实测 39 章造出 54 个
# origin=planning 角色（≈1.4/章），其中 58 个全书从未进正文。默认 2 留余量，
# 可用环境变量 CHARACTER_MAJOR_PER_CHAPTER_LIMIT 覆盖。
MAJOR_PER_CHAPTER_LIMIT = 2


# major 小传最小字段：缺任一即为「空壳」，打 bio_pending 留给升格补全。
# 只取身份/背景/性格三项——LLM 小传 prompt 要求的 12 个字段里，这三项缺了
# writer 就没法据以塑造人物；age/appearance 等缺失不影响写作。
MAJOR_BIO_MIN_FIELDS = ("identity", "background", "personality")

def normalize_tier(profile: Any) -> str:
    if not isinstance(profile, dict):
        return MAJOR
    return MINOR if profile.get("tier") == MINOR else MAJOR


def is_minor(profile: Any) -> bool:
    return normalize_tier(profile) == MINOR


def is_major(profile: Any) -> bool:
    return normalize_tier(profile) == MAJOR


def missing_bio_fields(profile: Any) -> List[str]:
    if not isinstance(profile, dict):
        return list(MAJOR_BIO_MIN_FIELDS)
    missing = []
    for field in MAJOR_BIO_MIN_FIELDS:
        value = profile.get(field)
        if isinstance(value, str):
            value = value.strip()
        if not value:
            missing.append(field)
    return missing


def mark_bio_status(profile: Dict[str, Any]) -> bool:
    """按最小字段校验设置/清除 bio_pending，返回是否仍待补全。"""
    if missing_bio_fields(profile):
        profile["bio_pending"] = True
        return True
    profile.pop("bio_pending", None)
    return False

def make_minor_profile(
    name: str,
    role_tag: str = "",
    description: str = "",
    first_chapter: Optional[Any] = None,
) -> Dict[str, Any]:
    return {
        "name": name,
        "role_tag": role_tag,
        "description": description,
        "tier": MINOR,
        "first_chapter": first_chapter,
        "appearances": [first_chapter] if first_chapter is not None else [],
    }


def record_appearance(profile: Dict[str, Any], chapter_id: Any) -> bool:
    appearances = profile.get("appearances")
    if not isinstance(appearances, list):
        appearances = []
        profile["appearances"] = appearances
    if chapter_id in appearances:
        return False
    appearances.append(chapter_id)
    return True


def known_names(characters: Any) -> Set[str]:
    names: Set[str] = set()
    if not isinstance(characters, dict):
        return names
    for info in characters.values():
        if isinstance(info, dict):
            name = info.get("name")
            if name:
                names.add(str(name))
    return names


def promotion_candidates(characters: Any) -> List[str]:
    result: List[str] = []
    if not isinstance(characters, dict):
        return result
    for info in characters.values():
        if not isinstance(info, dict) or not is_minor(info):
            continue
        appearances = info.get("appearances")
        if isinstance(appearances, list) and len(appearances) >= 2 and info.get("name"):
            result.append(str(info["name"]))
    return result
