"""规划期主要角色自动创建（spec §2）。

章节规划产出 required_roles（本章需要但名单缺失的功能性角色）时，
触发小规模角色生成（完整小传）→ tier=major。失败非致命：本章按现有
名单继续写。

三道闸（2026-08，docs/superpowers/specs/2026-08-14-major-creator-gates-design.md）。
起因：本模块曾对每个缺失岗位都生成并立即落盘，test11 实测 39 章造出 54 个
origin=planning 角色、58 个全书从未进正文（真正的孤儿工厂——F8 误归因给了
从无调用点的 CharacterSpawner）。

  闸 1 每章上限   per_chapter_limit()，超限截断并由 planning 报
                  major_creation_truncated；截断在 LLM 调用之前。
  闸 2 复用匹配   find_reusable()，按 identity/occupation/role_tag 找同职能
                  在场角色顶岗，不再只做精确重名去重；命中不占配额。
                  另把角色名单连同职能写进 prompt 作兜底。
  闸 3 采用门     create_major_characters 只生成不落盘（打 pending_adoption），
                  postprocess 拿到正文后调 adopt_pending_majors，只有名字真
                  出现在正文里的才入库，其余直接丢弃。
"""

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ..core.logger import get_logger
from .tier import MAJOR, MAJOR_PER_CHAPTER_LIMIT, mark_bio_status

_logger = get_logger("character.major_creator")


def per_chapter_limit() -> int:
    """闸 1 的每章上限；CHARACTER_MAJOR_PER_CHAPTER_LIMIT 可覆盖，非法值回落默认。"""
    raw = os.environ.get("CHARACTER_MAJOR_PER_CHAPTER_LIMIT", "")
    if str(raw).strip():
        try:
            return max(1, int(raw))
        except (TypeError, ValueError):
            pass
    return MAJOR_PER_CHAPTER_LIMIT

_GEN_SYSTEM = (
    "你是小说角色设定编辑。为指定的功能性角色岗位生成完整人物小传。"
    "必须返回 JSON 数组，每个元素包含 name、identity、age、gender、occupation、"
    "background、personality、abilities、goals、flaws、speech_style、appearance 字段。"
    "姓名必须具体（真名或固定代号），不得与已有角色重名。只输出 JSON 数组。"
)


# 判定「同职能」所需的最小共同片段长度。中文岗位名常见「抽查台同事」/
# 「抽查台检查员」这类只共享核心词的写法，纯子串包含判不出来；共享 1 个字
# （守卫/守夜人）则噪声太大。取 2。
_MIN_SHARED_CORE = 2

# 复用时跳过的角色状态前缀（与 character_orphan_gc 的归档标记对齐）
_UNAVAILABLE_STATUS = ("archived", "retired", "dead")

# 参与职能匹配的字段。刻意不含 name——姓名之间的偶然共字
# （王大夫 / 王大力）会误判成同职能。
_ROLE_FIELDS = ("identity", "occupation", "role_tag")


def _longest_common_run(a: str, b: str) -> int:
    """最长公共子串长度（岗位名都很短，朴素 DP 足够）。"""
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _is_available(profile: Dict[str, Any]) -> bool:
    return not str(profile.get("status") or "active").startswith(_UNAVAILABLE_STATUS)


def _role_descriptor(profile: Dict[str, Any]) -> str:
    for field in _ROLE_FIELDS:
        value = str(profile.get(field) or "").strip()
        if value:
            return value
    return ""


def find_reusable(characters: Any, role: str) -> Optional[Dict[str, Any]]:
    """闸 2：名单里已有能承担该职能的在场角色时返回它，否则 None。

    偏向「宁可复用」：多复用一次只是让老角色再出场，而漏判会新造一个
    大概率从不进正文的孤儿。
    """
    role = str(role or "").strip()
    if not role or not isinstance(characters, dict):
        return None
    for profile in characters.values():
        if not isinstance(profile, dict) or not _is_available(profile):
            continue
        name = str(profile.get("name") or "").strip()
        if name and (role in name or name in role):
            return profile
        for field in _ROLE_FIELDS:
            value = str(profile.get(field) or "").strip()
            if not value:
                continue
            if role in value or value in role:
                return profile
            if _longest_common_run(role, value) >= _MIN_SHARED_CORE:
                return profile
    return None


def collect_missing_roles(scenes: Any, known: Set[str]) -> List[str]:
    missing: List[str] = []
    for scene in scenes or []:
        roles = (
            scene.get("required_roles")
            if isinstance(scene, dict)
            else getattr(scene, "required_roles", None)
        )
        for role in roles or []:
            role = str(role).strip()
            if role and role not in known and role not in missing:
                missing.append(role)
    return missing


async def create_major_characters(
    work_path: str,
    work_id: str,
    db,
    role_descriptors: List[str],
    chapter_id: Any,
    async_llm_fn,
    genre: str = "",
) -> Dict[str, Any]:
    result: Dict[str, Any] = {"created": [], "reused": [], "truncated": []}
    if not role_descriptors or async_llm_fn is None:
        return result
    chars_path = Path(work_path) / "characters.json"
    characters: Dict[str, Any] = {}
    if chars_path.exists():
        try:
            loaded = json.loads(chars_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                characters = loaded
        except Exception as e:
            _logger.error(f"major_creator: characters.json 解析失败，跳过创建: {e}")
            return result
    existing_names = {
        str(v.get("name")) for v in characters.values()
        if isinstance(v, dict) and v.get("name")
    }

    # 闸 2：先拿已有角色顶岗。命中的岗位既不生成、也不占本章配额
    # （顺序同 minor_registrar 的 Pass1/Pass2）。
    pending_roles: List[str] = []
    for role in role_descriptors:
        role = str(role).strip()
        if not role:
            continue
        hit = find_reusable(characters, role)
        if hit is not None:
            result["reused"].append({"role": role, "name": str(hit.get("name") or "")})
            continue
        pending_roles.append(role)
    if not pending_roles:
        return result

    # 闸 1：每章上限，截断发生在 LLM 调用之前——省掉被截断岗位的生成成本。
    limit = per_chapter_limit()
    if len(pending_roles) > limit:
        result["truncated"] = pending_roles[limit:]
        _logger.warning(
            f"major_creator: 第{chapter_id}章规划期新增角色超限（{len(pending_roles)}>{limit}），"
            f"截断 {result['truncated']}"
        )
        pending_roles = pending_roles[:limit]
    if not pending_roles:
        return result

    # 闸 2 的 prompt 前置：把已有角色连同职能一起摆出来，让模型自己也能跳过
    # 重复岗位（零额外调用成本，与规则匹配互为兜底）。
    roster_lines = []
    for profile in characters.values():
        if not isinstance(profile, dict) or not _is_available(profile):
            continue
        name = str(profile.get("name") or "").strip()
        if not name:
            continue
        descriptor = _role_descriptor(profile)
        roster_lines.append(f"{name}（{descriptor}）" if descriptor else name)
    user_prompt = (
        f"作品题材：{genre or '未指定'}\n"
        f"已有角色（禁止重名；若其中已有能承担该职能者，请勿重复生成）："
        f"{'、'.join(roster_lines) or '无'}\n"
        f"第{chapter_id}章剧情需要以下功能性角色，请逐一生成完整小传：\n"
        + "\n".join(f"- {r}" for r in pending_roles)
    )
    try:
        response = await async_llm_fn(_GEN_SYSTEM, user_prompt)
        payload = _extract_json_array(str(response or ""))
    except Exception as e:
        _logger.warning(f"major_creator: 规划期角色生成失败（非致命）: {e}")
        return result
    created: List[Dict[str, Any]] = result["created"]
    for char in payload:
        if not isinstance(char, dict):
            continue
        name = str(char.get("name") or "").strip()
        if not name or name in existing_names:
            continue
        char["tier"] = MAJOR
        char["origin"] = "planning"
        char["first_chapter"] = chapter_id
        # 闸 3：规划期只交给本章 writer，不落盘。落盘推迟到 postprocess
        # 拿到正文后判定是否真被采用（adopt_pending_majors）。
        char["pending_adoption"] = True
        if mark_bio_status(char):
            _logger.warning(f"major_creator: 第{chapter_id}章规划期角色 {name} 小传缺字段，标记 bio_pending")
        existing_names.add(name)
        created.append(char)
    return result


def adopt_pending_majors(
    work_path: str,
    work_id: str,
    db,
    pending: List[Dict[str, Any]],
    chapter_id: Any,
    chapter_text: str,
) -> Dict[str, Any]:
    """闸 3：正文写完后，只把真正出现在正文里的规划期角色落盘。

    判定口径同 minor_registrar 的正文出场补记与 character_orphan_gc 的
    scan_orphans（名字在正文中的子串匹配）。未采用的直接丢弃——它们从未
    落过盘，所以不留任何痕迹。
    """
    report: Dict[str, Any] = {"adopted": [], "discarded": []}
    pending = [p for p in (pending or []) if isinstance(p, dict) and p.get("name")]
    if not pending or not work_path:
        return report
    chars_path = Path(work_path) / "characters.json"
    characters: Dict[str, Any] = {}
    if chars_path.exists():
        try:
            loaded = json.loads(chars_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                characters = loaded
        except Exception as e:
            _logger.error(f"major_creator: characters.json 解析失败，跳过采用: {e}")
            return report
    existing_names = {
        str(v.get("name")) for v in characters.values()
        if isinstance(v, dict) and v.get("name")
    }
    text = str(chapter_text or "")
    for profile in pending:
        name = str(profile["name"]).strip()
        if not name or name not in text:
            report["discarded"].append(name)
            continue
        if name in existing_names:
            continue
        adopted = {k: v for k, v in profile.items() if k != "pending_adoption"}
        adopted["appearances"] = [chapter_id]
        characters[f"char_{uuid.uuid4().hex[:8]}"] = adopted
        existing_names.add(name)
        report["adopted"].append(name)
        try:
            if db is not None:
                db.save_character_profile(work_id, name, adopted)
        except Exception as e:
            _logger.error(f"major_creator: SQLite 保存失败（非致命）{name}: {e}")
    if report["adopted"]:
        from ..core.storage import _atomic_json_dump
        _atomic_json_dump(chars_path, characters, ensure_ascii=False, indent=2)
    if report["discarded"]:
        _logger.info(
            f"major_creator: 第{chapter_id}章规划期角色未进正文，已丢弃 "
            f"{report['discarded']}"
        )
    return report


def _extract_json_array(text: str) -> List[Any]:
    text = text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        text = match.group(1).strip()
    try:
        data = json.loads(text)
    except Exception:
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end <= start:
            return []
        try:
            data = json.loads(text[start:end + 1])
        except Exception:
            return []
    return data if isinstance(data, list) else []
