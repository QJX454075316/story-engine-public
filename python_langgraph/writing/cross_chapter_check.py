"""F6: 跨章语义评分（规则实现，不调 LLM）。

test11 根因5：narrative_check 仅 4 项章内检查、100 起步浅扣分，
全书均分 95.1 虚高（ch27 悬念全丢、ch36 引号全缺仍高分）。

五个维度（权重可配，不适用的维度不计入加权）：
- continuity        悬念承接率 = 实体承接率 × 威胁线头承接率（前 30% 正文）
- repeated_revelation  F2 防线结果并入
- character_lint    F4 代词/特征 lint 结果并入
- timeline_anchor   F5 章级时间锚冲突并入
- format            章内格式：引号缺失/垃圾行/标题残留/分行诗体

输出结构化报告（每维度 code+score+issues+evidence），只降分告警，
不改写正文。
"""

from __future__ import annotations

import re
import statistics
from typing import Any, Dict, List, Optional

from .character_lint import lint_chapter_text, parse_characters
from .open_threads import extract_open_threads

DEFAULT_WEIGHTS = {
    "continuity": 30,
    "repeated_revelation": 20,
    "character_lint": 20,
    "timeline_anchor": 10,
    "format": 20,
}

HEAD_RATIO = 0.3
_CJK = re.compile(r"[一-鿿]")
_PUNCT = set("。，！？；：、“”…—·《》!?,.:;")


def _content_bigrams(text: str) -> set:
    chars = [c for c in text if _CJK.match(c)]
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}


def _phrase_carried(threat: str, head: str, min_len: int = 4) -> bool:
    """威胁句是否被开篇承接：句中任一连续 ≥min_len 字的 CJK 片段出现在
    开篇即算（碎片化的零散词共现不算，防止题材通用词误判承接）。"""
    chars = "".join(c for c in threat if _CJK.match(c))
    head_chars = "".join(c for c in head if _CJK.match(c))
    if len(chars) < min_len:
        return bool(chars) and chars in head_chars
    for i in range(len(chars) - min_len + 1):
        if chars[i:i + min_len] in head_chars:
            return True
    return False


# ── continuity ────────────────────────────────────────────────


def _check_continuity(
    content: str, prev_chapter: Dict[str, Any], character_names: List[str]
) -> Optional[Dict[str, Any]]:
    prev_content = str((prev_chapter or {}).get("content") or "")
    if not prev_content:
        return None
    threads = (prev_chapter or {}).get("open_threads")
    if not isinstance(threads, dict) or not threads:
        threads = extract_open_threads(prev_content, character_names)

    head = content[: max(1, int(len(content) * HEAD_RATIO))]

    entities = list(threads.get("present_characters") or [])
    if not entities:
        tail = prev_content[-600:]
        entities = [n for n in character_names if n and n in tail]
    threats = list(threads.get("threats") or [])
    if not entities and not threats:
        return None

    entity_rate = (
        sum(1 for name in entities if name in head) / len(entities)
        if entities else 1.0
    )
    if threats:
        carried = 0
        dropped = []
        for threat in threats:
            if _phrase_carried(str(threat), head):
                carried += 1
            else:
                dropped.append(str(threat)[:60])
        threat_rate = carried / len(threats)
    else:
        threat_rate = 1.0
        dropped = []

    # 有未解除威胁时以威胁承接率为准：角色名残留不能掩盖死局被整体
    # 丢弃（test11 ch27：角色都在，局面全换，应得 0 分）
    score = round((threat_rate if threats else entity_rate) * 100)
    issues = []
    if score < 40:
        issues.append({
            "code": "continuity_dropped",
            "message": (
                f"上一章开放线头在本章前30%承接不足"
                f"（实体承接 {entity_rate:.0%}，威胁线头承接 {threat_rate:.0%}）"
            ),
            "evidence": "；".join(dropped[:3]),
        })
    return {
        "code": "continuity",
        "score": score,
        "issues": issues,
        "entity_rate": round(entity_rate, 2),
        "threat_rate": round(threat_rate, 2),
    }


# ── format ────────────────────────────────────────────────────


def _check_format(content: str) -> Dict[str, Any]:
    issues: List[Dict[str, Any]] = []
    lines = [l.strip() for l in content.split("\n") if l.strip()]

    # 对话引号缺失：对话线索多而全角引号几乎为零
    speech = len(re.findall(r"(?:说|道|问|喊|答|开口|回答)[：:，。]", content))
    quotes = content.count("“")
    if speech >= 5 and quotes < speech * 0.3:
        issues.append({
            "code": "quote_missing",
            "message": f"疑似对话缺引号：对话线索 {speech} 处，全角引号仅 {quotes} 对",
            "evidence": f"speech={speech} quotes={quotes}",
        })

    # 垃圾行：正文前3行（跳过标题行）中的"第X章"式/纯序号残留必报；
    # "短且无标点孤行"仅在全章行数 ≥5 时才报（避免误伤极短测试正文）
    chapter_marker = re.compile(r"^第[零一二三四五六七八九十百\d]+章")
    pure_ordinal = re.compile(r"^[0-9零一二三四五六七八九十百]+$")
    for line in lines[1:4]:
        no_punct = not any(c in _PUNCT for c in line)
        marker_hit = bool(chapter_marker.match(line) or pure_ordinal.match(line))
        short_orphan = len(line) < 8 and no_punct and len(lines) >= 5
        if marker_hit or short_orphan:
            issues.append({
                "code": "garbage_line",
                "message": "正文开头存在疑似垃圾行（短、无标点或章号残留）",
                "evidence": line[:40],
            })

    # markdown 标题残留
    for line in lines:
        if re.match(r"^#{1,6}\s|^###", line):
            issues.append({
                "code": "title_residue",
                "message": "正文存在 Markdown 标题残留",
                "evidence": line[:40],
            })
            break

    # 分行诗体：全章平均行长 <15 字且行数 >80
    if len(lines) > 80:
        avg_len = statistics.mean(len(l) for l in lines)
        if avg_len < 15:
            issues.append({
                "code": "verse_layout",
                "message": f"疑似分行诗体排版：{len(lines)} 行，平均行长 {avg_len:.1f} 字",
                "evidence": " / ".join(lines[:3]),
            })

    distinct_codes = {i["code"] for i in issues}
    return {
        "code": "format",
        "score": max(0, 100 - 35 * len(distinct_codes)),
        "issues": issues,
    }


# ── main entry ────────────────────────────────────────────────


def check_cross_chapter(
    content: str,
    prev_chapter: Optional[Dict[str, Any]] = None,
    characters: Any = None,
    canon: Any = None,
    chapter_id: int = 0,
    plot_time: str = "",
    weights: Optional[Dict[str, int]] = None,
    allowed_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """跨章语义评分。返回 {"score", "dimensions": [...], "issues": [...]}。"""
    content = str(content or "")
    cards = parse_characters(characters)
    character_names = [str(c.get("name")).strip() for c in cards]
    merged_weights = dict(DEFAULT_WEIGHTS)
    merged_weights.update(weights or {})

    dimensions: List[Dict[str, Any]] = []

    if prev_chapter:
        dim = _check_continuity(content, prev_chapter, character_names)
        if dim is not None:
            dimensions.append(dim)

    if canon is not None and int(chapter_id or 0) > 0:
        try:
            from ..world.canon_revelations import detect_repeated_revelations

            rev_issues = detect_repeated_revelations(canon, chapter_id, content)
        except Exception:
            rev_issues = []
        dimensions.append({
            "code": "repeated_revelation",
            "score": max(0, 100 - 30 * len(rev_issues)),
            "issues": rev_issues,
            "penalty": min(8 * len(rev_issues), 24),
        })

    if cards:
        lint = lint_chapter_text(content, cards, allowed_names=allowed_names)
        dimensions.append({
            "code": "character_lint",
            "score": max(0, 100 - 3 * int(lint.get("penalty") or 0)),
            "issues": lint.get("issues") or [],
            "penalty": int(lint.get("penalty") or 0),
        })

    if str(plot_time or "").strip():
        try:
            from ..world.timeline_truth import check_chapter_time_anchor_conflict

            anchor_issues = check_chapter_time_anchor_conflict(content, plot_time)
        except Exception:
            anchor_issues = []
        dimensions.append({
            "code": "timeline_anchor",
            "score": max(0, 100 - 40 * len(anchor_issues)),
            "issues": anchor_issues,
        })

    dimensions.append(_check_format(content))

    total_weight = sum(merged_weights.get(d["code"], 10) for d in dimensions) or 1
    score = round(
        sum(d["score"] * merged_weights.get(d["code"], 10) for d in dimensions)
        / total_weight
    )
    for dim in dimensions:
        dim["weight"] = merged_weights.get(dim["code"], 10)

    all_issues = [issue for dim in dimensions for issue in dim["issues"]]
    return {"score": score, "dimensions": dimensions, "issues": all_issues}
