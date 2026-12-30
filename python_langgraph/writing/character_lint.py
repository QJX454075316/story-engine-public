"""F4: 角色卡硬约束下发 + 代词/特征一致性 lint（规则，不调 LLM）。

test11 根因4：角色卡的 gender/appearance 从未以硬约束进入写手上下文，
佟珂（女）连续 8 章被写成男性、钟恪的电子义眼串到苏砺身上。

本模块提供：
- parse_characters: 归一化 roles（JSON 字符串 / dict / list）为角色卡列表
- build_hard_cards: 每个出场角色一行静态硬卡，渲染为
  【出场角色硬设定 — 性别与外貌不得改变】段
- lint_chapter_text: ①代词一致性（角色名后 60 字窗口内他/她统计，
  反向 >3 且零正向才报，防止窗口内指代他人造成误伤）；②特征串台
  （独占外貌关键词出现在错误角色 ±40 字内且真正持有者不在场）。

失败只降分 + 结构化告警（code=character_gender_drift /
character_feature_transfer），不阻断产出、不自动改写正文。
"""

import json
import re
from typing import Any, Dict, List, Optional, Set

# 独占外貌标记词表：只有出现在某张角色卡 appearance 中才会激活映射
FEATURE_MARKERS = [
    "义眼", "义肢", "机械臂", "机械腿", "独臂", "独眼", "眼罩",
    "白发", "银发", "红瞳", "金瞳", "疤痕", "刺青", "纹身",
    "断指", "胎记", "轮椅", "跛脚",
]

# 代词一致性：角色名之后的窗口长度（前置窗口噪音大——"他递给X"的
# "他"多指他人，校准 test11 后只取尾随窗口）
PRONOUN_WINDOW = 60
# 反向代词数须 >3 且正向为 0 才报错
PRONOUN_REVERSE_THRESHOLD = 3
# 混性别同场时正向代词多指同场他人（test13 ch5 晏沉衣的「他」落进罗澜
# 窗口压掉 19 处真漂移）：窗口截断到下一个角色名后，反向 ≥8 且 >2×正向
# 也视为漂移；8 取自实测边界（真漂移最低 9，误报最高 5——test12 ch2 戚渊）
PRONOUN_DOMINANT_THRESHOLD = 8
FEATURE_WINDOW = 40

GENDER_PENALTY = 10
FEATURE_PENALTY = 5
# test12 根因：死者残响裴溯在 ch3 直接下令指挥三个活人（世界观 rules.death
# 明写"不能自主行动、不能长期对话"），未派定的反派澹台洄实体登场当帮手
OFFSTAGE_PENALTY = 8
DECEASED_PENALTY = 12
PENALTY_CAP = 30

# 身份字段里出现即判定为死者/残响类角色（只查身份字段，不查 background，
# 避免"父亲被清洗"这类他人死亡描述误伤活人角色）
DECEASED_IDENTITY_RE = re.compile(r"死亡|已死|亡故|去世|殁|遗体|残响|亡魂|幽灵")
# 能力字段里的显式行动禁令
DECEASED_ABILITY_RE = re.compile(r"不能自主行动|无法自主行动|不能主动行动|只能被读取|只能被接入")
# 角色名紧随其后的动作/发言动词（判定"实体登场"而非"被提及"）
ACTION_VERB_RE = re.compile(
    r"^[，,、：:\s]*(?:的(?:残响|声音|影像|残片|意志)|残响)?"
    r"[，,、：:\s]*(?:忽然|突然|猛地|轻轻|缓缓|已经|主动)?"
    r"(把|将|说|道|问|答|喊|叫|命令|下令|吩咐|嘱咐|按下|切断|掐断|撤出|推开|拉开|"
    r"推向|压住|接管|走|站|坐|蹲|抓|拿|递|接过|转身|抬手|抬眼|伸手|点头|摇头|皱眉|冷笑|"
    r"操作|接入|打开|关闭|启动|挂断|盯|看|望|扫)"
)
# 引述/回忆语境：命中则不算实体登场（"裴溯说过""生前……说"）
# test13 ch2 误报教训：闪回段落里"记得"离第二次点名超过 14 字——
# 窗口扩到 40 并补闪回常用词
QUOTED_MEMORY_RE = re.compile(
    r"生前|曾经|曾|当年|记得|回忆|遗言|留下的话|说过|那会儿|那时|小时候|从前|梦里|梦见"
)
MEMORY_LOOKBEHIND = 40
ACTION_HITS_FOR_OFFSTAGE = 2


def parse_characters(roles: Any) -> List[Dict[str, Any]]:
    """归一化 roles 输入为角色卡 dict 列表（带非空 name）。"""
    data = roles
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except Exception:
            return []
    if isinstance(data, dict):
        data = list(data.values())
    if not isinstance(data, list):
        return []
    result = []
    for item in data:
        if isinstance(item, dict) and str(item.get("name") or "").strip():
            result.append(item)
    return result


def _normalize_gender(raw: Any) -> str:
    text = str(raw or "")
    if "女" in text:
        return "女"
    if "男" in text:
        return "男"
    return ""


def _ability_bounds(card: Dict[str, Any]) -> tuple:
    """从 abilities/flaws 提取「会/不会」各一句。"""
    abilities = str(card.get("abilities") or "").strip()
    can, cannot = abilities, ""
    if abilities:
        m = re.search(r"但|不会|不擅长|缺乏", abilities)
        if m:
            can = abilities[: m.start()]
            cannot = abilities[m.start():]
            cannot = re.sub(r"^[；;，,。\s]*但?", "", cannot)
    if not cannot:
        cannot = str(card.get("flaws") or "").strip()
    can = re.sub(r"[；;，,。\s]+$", "", can)[:30] or "？"
    cannot = re.sub(r"[；;，,。\s]+$", "", cannot)[:30] or "？"
    return can, cannot



def is_deceased_card(card: Dict[str, Any]) -> bool:
    """角色卡是否为死者/残响类（不可自主行动）。"""
    identity = " ".join(
        str(card.get(k) or "")
        for k in ("status", "age", "role", "role_tag", "identity", "occupation")
    )
    if DECEASED_IDENTITY_RE.search(identity):
        return True
    return bool(DECEASED_ABILITY_RE.search(str(card.get("abilities") or "")))


def _action_hits(text: str, name: str) -> int:
    """角色名后紧跟动作/发言动词的次数（排除回忆/引述语境）。"""
    if not name:
        return 0
    hits = 0
    for m in re.finditer(re.escape(name), text):
        after = text[m.end(): m.end() + 12]
        if not ACTION_VERB_RE.match(after):
            continue
        # "说过""道过"属引述；名字前 14 字出现回忆词同样排除
        if after.lstrip("，,、：: ")[1:2] == "过":
            continue
        if QUOTED_MEMORY_RE.search(text[max(0, m.start() - MEMORY_LOOKBEHIND): m.start()]):
            continue
        hits += 1
    return hits


def build_hard_cards(
    characters: Any,
    present_names: Optional[List[str]] = None,
) -> str:
    """为出场角色生成一行式静态硬卡段；无匹配角色返回空串。"""
    cards = parse_characters(characters)
    if present_names is not None:
        wanted = {str(n).strip() for n in present_names if str(n).strip()}
        cards = [c for c in cards if str(c.get("name")).strip() in wanted]
    if not cards:
        return ""
    lines = ["【出场角色硬设定 — 性别与外貌不得改变】"]
    for card in cards:
        name = str(card.get("name")).strip()
        gender = _normalize_gender(card.get("gender")) or "？"
        age = str(card.get("age") or "？").strip()
        appearance = re.sub(r"\s+", " ", str(card.get("appearance") or "").strip())[:30] or "？"
        can, cannot = _ability_bounds(card)
        lines.append(
            f"{name}｜{gender}｜{age}｜外貌：{appearance}｜会：{can}；不会：{cannot}"
        )
    lines.append(
        "（以上为硬约束：性别代词、外貌标识、能力边界不得偏离；"
        "不得把一个角色的独有特征写到另一个角色身上。）"
    )

    dead = [c for c in cards if is_deceased_card(c)]
    if dead:
        lines.append("")
        lines.append("【死者／残响角色 — 不得自主行动】")
        for card in dead:
            lines.append(
                f"{str(card.get('name')).strip()}：只能在他人接入/读取时给出片段信息；"
                "禁止主动说话、下令、指挥他人、操作设备、移动或以行动主语出现。"
            )

    if present_names is not None:
        lines.append("")
        lines.append(
            "【本章在场白名单】" + "、".join(sorted(
                {str(c.get("name")).strip() for c in cards}
            ))
        )
        lines.append(
            "（只有白名单角色可实体登场；名单外角色不得出现对白、动作或到场，"
            "确需涉及只能通过他人转述、书面记录或回忆呈现。）"
        )
    return "\n".join(lines)


def build_feature_owner_map(characters: Any) -> Dict[str, Set[str]]:
    """外貌关键词 → 持有者名字集合（仅当关键词出现在角色卡 appearance 中）。"""
    owners: Dict[str, Set[str]] = {}
    for card in parse_characters(characters):
        appearance = str(card.get("appearance") or "")
        name = str(card.get("name")).strip()
        for marker in FEATURE_MARKERS:
            if marker in appearance:
                owners.setdefault(marker, set()).add(name)
    return owners


def _lint_gender(text: str, cards: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    issues = []
    all_names = [str(c.get("name")).strip() for c in cards]
    for card in cards:
        name = str(card.get("name")).strip()
        gender = _normalize_gender(card.get("gender"))
        if not gender or name not in text:
            continue
        # 死者/残响角色跳过：其名字旁的代词几乎总指向接入者
        # （test12 ch5"裴溯…她盯了它一整夜"×4 全是裴雾，稳定误报）
        if is_deceased_card(card):
            continue
        other_names = [n for n in all_names if n and n != name]
        forward_pronoun = "她" if gender == "女" else "他"
        reverse_pronoun = "他" if gender == "女" else "她"
        forward = reverse = 0
        first_evidence = ""
        for m in re.finditer(re.escape(name), text):
            window = text[m.end(): m.end() + PRONOUN_WINDOW]
            # 窗口截断到下一个角色名：其后的代词归属对方
            for other in other_names:
                idx = window.find(other)
                if idx != -1:
                    window = window[:idx]
            forward += window.count(forward_pronoun)
            hits = window.count(reverse_pronoun)
            reverse += hits
            if hits and not first_evidence:
                first_evidence = text[m.start(): m.end() + len(window)]
        exclusive_drift = reverse > PRONOUN_REVERSE_THRESHOLD and forward == 0
        dominant_drift = (
            reverse >= PRONOUN_DOMINANT_THRESHOLD and reverse > 2 * forward
        )
        if exclusive_drift or dominant_drift:
            issues.append({
                "code": "character_gender_drift",
                "character": name,
                "message": (
                    f"{name} 卡片性别为{gender}，正文却以「{reverse_pronoun}」指代 "
                    f"{reverse} 处（「{forward_pronoun}」仅 {forward} 处）"
                ),
                "count_reverse": reverse,
                "count_forward": forward,
                "evidence": first_evidence[:120],
            })
    return issues


def _lint_feature_transfer(
    text: str, cards: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    owners_map = build_feature_owner_map(cards)
    if not owners_map:
        return []
    all_names = [str(c.get("name")).strip() for c in cards]
    issues = []
    seen = set()
    for marker, owners in owners_map.items():
        for m in re.finditer(re.escape(marker), text):
            start = max(0, m.start() - FEATURE_WINDOW)
            end = min(len(text), m.end() + FEATURE_WINDOW)
            window = text[start:end]
            if any(owner in window for owner in owners):
                continue
            for name in all_names:
                if name in owners or name not in window:
                    continue
                key = (marker, name)
                if key in seen:
                    continue
                seen.add(key)
                issues.append({
                    "code": "character_feature_transfer",
                    "character": name,
                    "message": (
                        f"「{marker}」是 {'、'.join(sorted(owners))} 的独有外貌标识，"
                        f"却出现在 {name} 附近"
                    ),
                    "marker": marker,
                    "owners": sorted(owners),
                    "evidence": window[:120],
                })
    return issues



def _lint_deceased_action(text: str, cards: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """死者/残响角色以行动主语出现（说、下令、操作设备）。"""
    issues = []
    for card in cards:
        if not is_deceased_card(card):
            continue
        name = str(card.get("name")).strip()
        hits = _action_hits(text, name)
        if hits >= 1:
            issues.append({
                "code": "deceased_character_acting",
                "character": name,
                "hits": hits,
                "message": (
                    f"死者／残响角色「{name}」在正文中以行动主语出现 {hits} 次"
                    "（说话／下令／操作设备），违反角色卡的不可自主行动约束"
                ),
            })
    return issues


def _lint_offstage(
    text: str, cards: List[Dict[str, Any]], allowed_names: Optional[List[str]]
) -> List[Dict[str, Any]]:
    """白名单外角色实体登场（被提及不算，需带动作/发言）。"""
    if allowed_names is None:
        return []
    allowed = {str(n).strip() for n in allowed_names if str(n).strip()}
    if not allowed:
        return []
    issues = []
    for card in cards:
        name = str(card.get("name")).strip()
        if not name or name in allowed:
            continue
        hits = _action_hits(text, name)
        if hits >= ACTION_HITS_FOR_OFFSTAGE:
            issues.append({
                "code": "character_offstage",
                "character": name,
                "hits": hits,
                "message": (
                    f"角色「{name}」不在本章大纲派定名单内，却实体登场 {hits} 次"
                    "（带对白或动作）"
                ),
            })
    return issues


def lint_chapter_text(
    text: str,
    characters: Any,
    pronoun_window: int = PRONOUN_WINDOW,
    feature_window: int = FEATURE_WINDOW,
    allowed_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """章级角色一致性 lint。返回 {"issues": [...], "penalty": int}。"""
    del pronoun_window, feature_window  # 目前用模块级窗口常量，保留参数占位
    text = str(text or "")
    cards = parse_characters(characters)
    if not text or not cards:
        return {"issues": [], "penalty": 0}
    issues = (
        _lint_gender(text, cards)
        + _lint_feature_transfer(text, cards)
        + _lint_deceased_action(text, cards)
        + _lint_offstage(text, cards, allowed_names)
    )
    penalty_by_code = {
        "character_gender_drift": GENDER_PENALTY,
        "deceased_character_acting": DECEASED_PENALTY,
        "character_offstage": OFFSTAGE_PENALTY,
    }
    penalty = 0
    for issue in issues:
        penalty += penalty_by_code.get(issue["code"], FEATURE_PENALTY)
    return {"issues": issues, "penalty": min(penalty, PENALTY_CAP)}
