"""F2: 已揭示事实账本 + 重复揭示防线（规则实现，不调 LLM）。

test11 根因1：苏砺父母死因（谋杀）被当作"首次揭露"写了 5 次。
canon 里没有"已经揭示过什么"的滚动账本，写手每章都以为自己在首揭。

三侧接线：
- 抽取侧 extract_and_register_revelations：章节定稿后抽取本章揭示句，
  以 canon_type="revelation" 节点落 canon（章号进披露窗口，known_by 进
  knowledge），命中旧账的不重复入账
- 注入侧 revealed_facts：滚动已揭示清单（按重要度预算截断），由
  canon_context.build_writer_context 渲染 + 硬指令
- 防线侧 detect_repeated_revelations：新章揭示句命中旧账 →
  code=repeated_revelation 告警，只降分不改写正文
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

# 揭示句式标记（含其一即为候选揭示句）
REVEAL_PATTERNS = [
    "原来", "竟然", "真相", "不是意外", "死因", "死于", "凶手",
    "亲手", "承认", "坦白", "谋杀", "早就知道", "这才知道",
    "第一次知道", "隐瞒", "蓄意", "真实身份", "背叛",
]

# 强关键词：候选句与旧账同时含有其一即判重复
STRONG_KEYWORDS = [
    "谋杀", "凶手", "死因", "真相", "身世", "真实身份", "背叛", "告密", "叛徒",
]

# 内容二元组黑名单（揭示套话，不作为匹配锚点）
_BIGRAM_STOPLIST = {"原来", "竟然", "这不", "不是", "就是", "的确", "难道"}
_STOPCHARS = set("的了是在就那这一和有不我你他她它其中于被把没都还又")

MIN_SENTENCE_CHARS = 6
MIN_STRONG_SENTENCE_CHARS = 3
MAX_REVELATIONS_PER_CHAPTER = 8
SHARED_BIGRAM_THRESHOLD = 3
KNOWN_BY_WINDOW = 80

_CJK = re.compile(r"[一-鿿]")


def _sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[。！？!?])\s*|\n+", str(text or ""))
    return [p.strip() for p in parts if p.strip()]


def _content_bigrams(text: str) -> set:
    chars = [c for c in text if _CJK.match(c)]
    grams = set()
    for i in range(len(chars) - 1):
        gram = chars[i] + chars[i + 1]
        if gram in _BIGRAM_STOPLIST:
            continue
        if chars[i] in _STOPCHARS and chars[i + 1] in _STOPCHARS:
            continue
        grams.add(gram)
    return grams


def extract_revelation_sentences(
    text: str, max_items: int = MAX_REVELATIONS_PER_CHAPTER
) -> List[str]:
    """抽取候选揭示句（去重、保持出现顺序）。"""
    hits: List[str] = []
    seen = set()
    for sentence in _sentences(text):
        matched = [p for p in REVEAL_PATTERNS if p in sentence]
        if not matched:
            continue
        strong = any(k in sentence for k in STRONG_KEYWORDS)
        min_len = MIN_STRONG_SENTENCE_CHARS if strong else MIN_SENTENCE_CHARS
        if len(sentence) < min_len:
            continue
        key = re.sub(r"[“”\"\s]", "", sentence)
        if key in seen:
            continue
        seen.add(key)
        hits.append(sentence)
        if len(hits) >= max_items:
            break
    return hits


def is_repeated_revelation(candidate: str, fact_text: str) -> bool:
    """候选揭示句是否复述了旧账事实：强关键词共现，或内容二元组重叠 ≥3。"""
    for keyword in STRONG_KEYWORDS:
        if keyword in candidate and keyword in fact_text:
            return True
    shared = _content_bigrams(candidate) & _content_bigrams(fact_text)
    return len(shared) >= SHARED_BIGRAM_THRESHOLD


def _node_chapter(node: Any) -> int:
    try:
        chapter = int(getattr(node, "disclosure_window_start", 0) or 0)
    except (TypeError, ValueError):
        chapter = 0
    if chapter > 0:
        return chapter
    m = re.search(r"第(\d+)章", str(getattr(node, "title", "") or ""))
    return int(m.group(1)) if m else 0


def revealed_facts(
    canon: Any,
    before_chapter: Optional[int] = None,
    max_items: int = 20,
    char_budget: int = 1500,
) -> List[Dict[str, Any]]:
    """滚动已揭示清单：revelation 节点 + 已披露节点，预算内优先保留主线级。"""
    known_by_map: Dict[str, List[str]] = {}
    for ks in getattr(canon, "knowledge", []) or []:
        if getattr(ks, "holder_type", "") == "character" and (
            getattr(ks, "known_progress", 0) or 0
        ) > 0:
            known_by_map.setdefault(ks.canon_id, []).append(str(ks.holder_id))

    facts = []
    for node in (getattr(canon, "nodes", {}) or {}).values():
        is_revelation = getattr(node, "canon_type", "") == "revelation"
        disclosed = (
            getattr(node, "status", "") == "disclosed"
            or (getattr(node, "reader_knowledge", 0) or 0) >= 80
        )
        if not (is_revelation or disclosed):
            continue
        chapter = _node_chapter(node)
        if chapter <= 0:
            continue
        if before_chapter is not None and chapter >= int(before_chapter):
            continue
        summary = str(
            getattr(node, "public_surface", "")
            or getattr(node, "actual_canon", "")
            or getattr(node, "title", "")
        ).strip()
        if not summary:
            continue
        facts.append({
            "canon_id": getattr(node, "id", ""),
            "chapter": chapter,
            "summary": summary,
            "importance": int(getattr(node, "importance", 5) or 5),
            "known_by": sorted(set(known_by_map.get(getattr(node, "id", ""), []))),
        })

    # 预算截断：重要度优先，再按时间序展示
    facts.sort(key=lambda f: (-f["importance"], f["chapter"]))
    kept, used = [], 0
    for fact in facts:
        cost = len(fact["summary"]) + 12
        if len(kept) >= max_items or used + cost > char_budget:
            continue
        kept.append(fact)
        used += cost
    kept.sort(key=lambda f: f["chapter"])
    return kept


def _known_by(text: str, sentence: str, character_names: Iterable[str]) -> List[str]:
    pos = text.find(sentence)
    if pos < 0:
        window = sentence
    else:
        start = max(0, pos - KNOWN_BY_WINDOW)
        end = min(len(text), pos + len(sentence) + KNOWN_BY_WINDOW)
        window = text[start:end]
    names = []
    for name in character_names or []:
        name = str(name or "").strip()
        if name and name in window:
            names.append(name)
    return names


def extract_and_register_revelations(
    canon: Any,
    chapter: int,
    text: str,
    character_names: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """抽取本章揭示句并入账；命中旧账的记为 repeated 且不重复入账。"""
    text = str(text or "")
    chapter = int(chapter or 0)
    revelations: List[Dict[str, Any]] = []
    repeated: List[Dict[str, Any]] = []
    if not text or chapter <= 0:
        return {"revelations": [], "repeated": []}

    existing = revealed_facts(canon, before_chapter=None, max_items=200, char_budget=60000)
    for sentence in extract_revelation_sentences(text):
        matched = None
        for fact in existing:
            if is_repeated_revelation(sentence, fact["summary"]):
                matched = fact
                break
        if matched is not None:
            if matched["chapter"] < chapter:
                repeated.append({
                    "sentence": sentence[:120],
                    "matched_chapter": matched["chapter"],
                    "matched_summary": matched["summary"][:120],
                })
            continue

        known_by = _known_by(text, sentence, character_names)
        node = canon.register_node(
            title=f"第{chapter}章揭示：{sentence[:24]}",
            actual_canon=sentence[:200],
            canon_type="revelation",
            public_surface=sentence[:160],
            chapter=chapter,
            importance=6,
            disclosure_window_start=chapter,
            disclosure_window_end=chapter,
        )
        node.status = "disclosed"
        node.reader_knowledge = max(getattr(node, "reader_knowledge", 0) or 0, 100.0)
        canon.update_knowledge(
            node.id, "reader", "reader", 100.0, sentence[:120], 80.0, chapter, "partial"
        )
        for name in known_by:
            canon.update_knowledge(
                node.id, "character", name, 100.0, sentence[:120], 80.0, chapter, "accurate"
            )
        entry = {
            "canon_id": node.id,
            "chapter": chapter,
            "summary": sentence[:160],
            "known_by": known_by,
        }
        revelations.append(entry)
        existing.append({
            "canon_id": node.id,
            "chapter": chapter,
            "summary": sentence,
            "importance": 6,
            "known_by": known_by,
        })
    return {"revelations": revelations, "repeated": repeated}


def detect_repeated_revelations(
    canon: Any, chapter: int, text: str, max_issues: int = 5
) -> List[Dict[str, Any]]:
    """防线：本章揭示句命中既往章节已揭示清单 → 结构化告警（不改写正文）。"""
    facts = revealed_facts(
        canon, before_chapter=int(chapter or 0), max_items=200, char_budget=60000
    )
    if not facts:
        return []
    issues: List[Dict[str, Any]] = []
    flagged_facts = set()
    for sentence in extract_revelation_sentences(text):
        for fact in facts:
            if fact["canon_id"] in flagged_facts:
                continue
            if is_repeated_revelation(sentence, fact["summary"]):
                flagged_facts.add(fact["canon_id"])
                issues.append({
                    "code": "repeated_revelation",
                    "message": (
                        f"第{fact['chapter']}章已揭示的信息被再次当作新发现书写："
                        f"{fact['summary'][:60]}"
                    ),
                    "matched_chapter": fact["chapter"],
                    "evidence": sentence[:120],
                    "fact_summary": fact["summary"][:120],
                })
                if len(issues) >= max_issues:
                    return issues
                break
    return issues
