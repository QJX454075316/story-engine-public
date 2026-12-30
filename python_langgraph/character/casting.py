"""M1 角色资格门（Casting Gate）——排戏前过滤，见 docs/叙事账本与角色资格门 spec。

test12 根因 A：规划层没有"死者/在场名单"概念，DecisionModel 照常给死者
生成动机、SceneDirector 照常派活，写手拿到的 beat 指令与硬卡自相矛盾。
本模块提供纯函数：状态解析、演员表构建、决策名单过滤、残响素材注入、
beat 校验。全部规则实现，不调 LLM。
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from ..writing.character_lint import (
    ACTION_VERB_RE,
    is_deceased_card,
    parse_characters,
)

VALID_STATUSES = ("alive", "deceased", "echo", "single_scene")


def resolve_status(card: Dict[str, Any]) -> str:
    """角色状态单一真相源：显式 status 字段优先，否则由身份字段推导。"""
    explicit = str(card.get("status") or "").strip().lower()
    if explicit in VALID_STATUSES:
        return explicit
    if is_deceased_card(card):
        return "deceased"
    appearances = card.get("appearances")
    if isinstance(appearances, list) and len(appearances) == 1:
        return "single_scene"
    return "alive"


def build_cast(
    roles: Any,
    allowed_names: Optional[List[str]] = None,
) -> Dict[str, List[str]]:
    """本章演员表：{"actors": 可排戏的活人, "echoes": 在名单内的死者/残响,
    "offstage": 名单外角色}。allowed_names=None 时全员视为在场（兼容旧行为）。"""
    cards = parse_characters(roles)
    allowed = None
    if allowed_names is not None:
        allowed = {str(n).strip() for n in allowed_names if str(n).strip()} or None
    actors, echoes, offstage = [], [], []
    for card in cards:
        name = str(card.get("name")).strip()
        status = resolve_status(card)
        if allowed is not None and name not in allowed:
            offstage.append(name)
            continue
        if status in ("deceased", "echo"):
            echoes.append(name)
        else:
            actors.append(name)
    return {"actors": actors, "echoes": echoes, "offstage": offstage}


def filter_decision_names(
    character_names: List[str], roles: Any,
    allowed_names: Optional[List[str]] = None,
) -> List[str]:
    """决策/对白规划只保留演员表内的活人。"""
    cast = build_cast(roles, allowed_names)
    keep = set(cast["actors"])
    return [n for n in character_names if str(n).strip() in keep]


def echo_material_block(roles: Any, allowed_names: Optional[List[str]] = None) -> str:
    """死者/残响角色的素材注入段：可被读取的素材，不是可行动的角色。

    注意：**不按在场白名单过滤**——死者是设定级素材，未派定的章节里模型
    也常会提及（test13 ch1：罗汐未派定→素材块为空→写手让她行动，lint
    事后才抓到）。约束是禁止性的，全量下发无副作用。allowed_names 参数
    保留仅为兼容旧调用。"""
    del allowed_names
    cards = parse_characters(roles)
    lines = []
    for card in cards:
        name = str(card.get("name")).strip()
        if resolve_status(card) not in ("deceased", "echo"):
            continue
        abilities = re.sub(r"\s+", " ", str(card.get("abilities") or "").strip())[:60]
        lines.append(
            f"{name}（残响素材）：只能在他人接入/读取时给出片段信息"
            + (f"；{abilities}" if abilities else "")
        )
    if not lines:
        return ""
    return (
        "【残响素材 — 只可被读取，不可行动】\n"
        + "\n".join(f"- {l}" for l in lines)
        + "\n（以上角色为死者/残响：正文中禁止其主动说话、下令、指挥他人、"
        "操作设备或以行动主语出现；其信息只能通过接入者读取、纸带残痕、"
        "预设装置触发等被动方式呈现。）"
    )


def _scene_text_fields(scene: Dict[str, Any]):
    """遍历 scene dict 里的字符串字段（含 beats 列表内的）。"""
    for key, value in scene.items():
        if isinstance(value, str):
            yield scene, key, value
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    for k2, v2 in item.items():
                        if isinstance(v2, str):
                            yield item, k2, v2
                elif isinstance(item, str):
                    pass  # 纯字符串列表元素不改写（无法就地替换约束）


def sanitize_scene_beats(
    scenes: Optional[List[Dict[str, Any]]], roles: Any,
) -> Tuple[Optional[List[Dict[str, Any]]], List[Dict[str, Any]]]:
    """beat 校验：死者以行动主语出现在场景指令里 → 就地追加被动化约束。

    返回 (scenes, fixes)。不删 beat（剧情节拍仍需要该信息点），只把指令
    改写为"由接入者读取呈现"，让写手拿到的指令与硬卡一致。
    """
    if not scenes:
        return scenes, []
    cards = parse_characters(roles)
    dead_names = [
        str(c.get("name")).strip() for c in cards
        if resolve_status(c) in ("deceased", "echo")
    ]
    if not dead_names:
        return scenes, []
    fixes = []
    for idx, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            continue
        for holder, key, text in _scene_text_fields(scene):
            for name in dead_names:
                hit = False
                for m in re.finditer(re.escape(name), text):
                    if ACTION_VERB_RE.match(text[m.end(): m.end() + 12]):
                        hit = True
                        break
                if hit and "（残响素材" not in text:
                    holder[key] = (
                        text
                        + f"（残响素材：{name}不得主动行动，本拍信息由在场者接入/读取呈现）"
                    )
                    fixes.append({"scene": idx, "field": key, "character": name})
    return scenes, fixes
