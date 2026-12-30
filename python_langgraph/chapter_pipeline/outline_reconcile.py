"""F3: 大纲-正文对账（规则先行，不调 LLM）。

test11 根因2：ch12 大纲要求的事件已在 ch10 正文发生过，写手照大纲
重演了一遍。场景规划前把本章大纲节拍与 canon 已发生事实比对，
已消费节拍就地注明「此事件已在第 N 章发生，不得重演」。

匹配规则：节拍与 canon 节点文本的 CJK 二元组包含度
|beat ∩ node| / |beat| ≥ 0.6（节拍短、节点文本长，用包含度而非 Jaccard）。
只比对 chapter < 当前章 的节点；当前章/未来章节点（含本章大纲自注册的
节点）一律忽略。
"""

import re
from typing import Any, Dict, List

CONTAINMENT_THRESHOLD = 0.6
MIN_BEAT_CHARS = 8

_CJK = re.compile(r"[一-鿿]")


def _bigrams(text: str) -> set:
    chars = [c for c in text if _CJK.match(c)]
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}


def _split_beats(outline: str) -> List[str]:
    parts = re.split(r"(?<=[。；;！？])\s*|\n+", outline)
    return [p.strip() for p in parts if p.strip()]


def _node_field(node: Any, key: str, default: Any = "") -> Any:
    if isinstance(node, dict):
        return node.get(key, default)
    return getattr(node, key, default)


def _node_chapter(node: Any) -> int:
    """节点的发生章号：chapter 字段 > disclosure_window_start > 标题「第N章」。

    CanonNode.to_dict 不含 chapter 字段——register_node(chapter=ch) 的
    章号只落在披露窗口与标题里。
    """
    for key in ("chapter", "disclosure_window_start"):
        try:
            value = int(_node_field(node, key, 0) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    m = re.search(r"第(\d+)章", str(_node_field(node, "title", "") or ""))
    return int(m.group(1)) if m else 0


def reconcile_outline_with_canon(
    chapter_outline: str,
    canon_nodes: Any,
    current_chapter: int,
) -> Dict[str, Any]:
    """比对大纲节拍与既往章节 canon 事实。

    返回 {"outline": 注明后的大纲, "consumed": [{"beat", "chapter", "node_title"}]}。
    无命中时 outline 原样返回。
    """
    outline = str(chapter_outline or "")
    nodes = list(canon_nodes or [])
    if not outline or not nodes:
        return {"outline": outline, "consumed": []}

    past_nodes = []
    for node in nodes:
        chapter = _node_chapter(node)
        if 0 < chapter < int(current_chapter or 0):
            text = "".join(
                str(_node_field(node, key, "") or "")
                for key in ("title", "public_surface", "actual_canon")
            )
            grams = _bigrams(text)
            if grams:
                past_nodes.append((chapter, str(_node_field(node, "title", "")), grams))
    if not past_nodes:
        return {"outline": outline, "consumed": []}

    consumed = []
    annotated_parts = []
    for beat in _split_beats(outline):
        hit = None
        if len(beat) >= MIN_BEAT_CHARS:
            beat_grams = _bigrams(beat)
            if beat_grams:
                for chapter, title, node_grams in past_nodes:
                    containment = len(beat_grams & node_grams) / len(beat_grams)
                    if containment >= CONTAINMENT_THRESHOLD:
                        hit = (chapter, title)
                        break
        if hit:
            consumed.append({"beat": beat, "chapter": hit[0], "node_title": hit[1]})
            annotated_parts.append(
                f"（大纲对账）以下事件已在第{hit[0]}章发生，不得重演，"
                f"只能作为既成事实推进其后果：{beat}"
            )
        else:
            annotated_parts.append(beat)

    if not consumed:
        return {"outline": outline, "consumed": []}
    return {"outline": "\n".join(annotated_parts), "consumed": consumed}
