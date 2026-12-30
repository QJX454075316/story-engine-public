"""Ensure per-chapter outline items exist before writing chapters."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .core.json_utils import extract_json
from .outline_model import (
    OutlineDoc,
    OutlineChapter,
    parse_chapter_order as _parse_chapter_order,
    _cn_to_int as _cn_to_int,
)


OutlineLLM = Callable[[str, str], str]
AsyncOutlineLLM = Callable[[str, str], Awaitable[str]]


def _read_work_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _load_work_anchor(work_dir: Path) -> str:
    """Build a compact work-identity block for outline/timeline prompts.

    Without title/genre/characters/worldview in the prompt, batch expansion
    on a sparse work hallucinates an unrelated story (test9: an urban-fantasy
    plot line was generated into a space-opera work). Missing files degrade
    gracefully to an empty string.
    """
    lines: List[str] = []

    meta = _read_work_json(work_dir / ".novel" / "meta.json")
    if isinstance(meta, dict):
        title = str(meta.get("title") or "").strip()
        genre = str(meta.get("genre") or "").strip()
        if title:
            lines.append(f"作品：{title}" + (f"（{genre}）" if genre else ""))

    worldviews = _read_work_json(work_dir / "worldviews.json")
    if isinstance(worldviews, dict):
        for wv in worldviews.values():
            if not isinstance(wv, dict):
                continue
            name = str(wv.get("name") or "").strip()
            wtype = str(wv.get("type") or "").strip()
            if name:
                lines.append(f"世界观：{name}" + (f"（{wtype}）" if wtype else ""))
            power = wv.get("power_system")
            if isinstance(power, dict):
                levels = power.get("levels")
                if isinstance(levels, list) and levels:
                    lines.append("力量体系：" + " → ".join(str(l) for l in levels[:8]))
            factions = wv.get("factions")
            if isinstance(factions, list) and factions:
                names = [str(f.get("name")) for f in factions[:6] if isinstance(f, dict) and f.get("name")]
                if names:
                    lines.append("主要势力：" + "、".join(names))
            break  # one worldview is enough for anchoring

    characters = _read_work_json(work_dir / "characters.json")
    if isinstance(characters, dict):
        char_lines = []
        for ch in characters.values():
            if not isinstance(ch, dict):
                continue
            name = str(ch.get("name") or "").strip()
            if not name:
                continue
            bits = [name]
            for key in ("identity", "occupation"):
                val = str(ch.get(key) or "").strip()
                if val:
                    bits.append(val)
            goals = str(ch.get("goals") or "").strip()
            entry = f"{bits[0]}（{'/'.join(bits[1:])}）" if len(bits) > 1 else bits[0]
            if goals:
                entry += f"：{goals[:60]}"
            char_lines.append(entry)
            if len(char_lines) >= 8:
                break
        if char_lines:
            lines.append("登场角色（只能使用这些角色，禁止发明新主角）：")
            lines.extend(f"- {c}" for c in char_lines)

    return "\n".join(lines)


def ensure_outline_for_chapter(
    work_path: str | Path,
    chapter_no: int,
    model_config: Optional[Dict[str, Any]] = None,
    *,
    batch_size: int = 10,
    llm_fn: Optional[OutlineLLM] = None,
) -> Dict[str, Any]:
    """Ensure outline.json contains a concrete item for chapter_no.

    Returns a small artifact with the selected outline item and a compact
    `chapter_outline` string suitable for WriterAgent context injection.
    """
    work_dir = Path(work_path).expanduser().resolve()
    outline_path = work_dir / "outline.json"
    doc = OutlineDoc.load(outline_path)

    existing = doc.find_chapter(chapter_no)
    if existing:
        item = existing.to_dict()
        return {
            "generated": False,
            "chapter_no": chapter_no,
            "chapter_outline_item": item,
            "chapter_outline": format_outline_item(item),
            "outline_path": str(outline_path),
        }

    total_chapters = doc.total_chapters_hint or 50
    batch_size = max(int(batch_size or 10), 1)
    batch_start = max(int(chapter_no or 1), 1)
    batch_end = min(total_chapters, batch_start + batch_size - 1)

    response = _call_outline_llm(
        doc.to_dict(),
        batch_start,
        batch_end,
        model_config or {},
        anchor=_load_work_anchor(work_dir),
        llm_fn=llm_fn,
    )
    new_items = _extract_items(response)
    if not new_items:
        raise RuntimeError(f"Outline guard produced no items for chapter {chapter_no}")

    doc.total_chapters_hint = doc.total_chapters_hint or total_chapters
    doc.merge_chapters([OutlineChapter.from_dict(it) for it in new_items])
    doc.save(outline_path)

    selected = doc.find_chapter(chapter_no)
    selected_item = selected.to_dict() if selected else OutlineChapter.from_dict(new_items[0]).to_dict()
    return {
        "generated": True,
        "chapter_no": chapter_no,
        "batch_start": batch_start,
        "batch_end": batch_end,
        "generated_count": len(new_items),
        "chapter_outline_item": selected_item,
        "chapter_outline": format_outline_item(selected_item),
        "outline_path": str(outline_path),
    }


async def aensure_outline_for_chapter(
    work_path: str | Path,
    chapter_no: int,
    model_config: Optional[Dict[str, Any]] = None,
    *,
    batch_size: int = 10,
    llm_fn: Optional[OutlineLLM] = None,
    async_llm_fn: Optional[AsyncOutlineLLM] = None,
) -> Dict[str, Any]:
    """Async variant of ensure_outline_for_chapter."""
    work_dir = Path(work_path).expanduser().resolve()
    outline_path = work_dir / "outline.json"
    doc = OutlineDoc.load(outline_path)

    existing = doc.find_chapter(chapter_no)
    if existing:
        item = existing.to_dict()
        return {
            "generated": False,
            "chapter_no": chapter_no,
            "chapter_outline_item": item,
            "chapter_outline": format_outline_item(item),
            "outline_path": str(outline_path),
        }

    total_chapters = doc.total_chapters_hint or 50
    batch_size = max(int(batch_size or 10), 1)
    batch_start = max(int(chapter_no or 1), 1)
    batch_end = min(total_chapters, batch_start + batch_size - 1)

    response = await _acall_outline_llm(
        doc.to_dict(),
        batch_start,
        batch_end,
        model_config or {},
        anchor=_load_work_anchor(work_dir),
        llm_fn=llm_fn,
        async_llm_fn=async_llm_fn,
    )
    new_items = _extract_items(response)
    if not new_items:
        raise RuntimeError(f"Outline guard produced no items for chapter {chapter_no}")

    doc.total_chapters_hint = doc.total_chapters_hint or total_chapters
    doc.merge_chapters([OutlineChapter.from_dict(it) for it in new_items])
    doc.save(outline_path)

    selected = doc.find_chapter(chapter_no)
    selected_item = selected.to_dict() if selected else OutlineChapter.from_dict(new_items[0]).to_dict()
    return {
        "generated": True,
        "chapter_no": chapter_no,
        "batch_start": batch_start,
        "batch_end": batch_end,
        "generated_count": len(new_items),
        "chapter_outline_item": selected_item,
        "chapter_outline": format_outline_item(selected_item),
        "outline_path": str(outline_path),
    }


def write_plot_timeline_events(
    timeline_path: Path,
    timeline: Dict[str, Any],
    new_events: List[Dict[str, Any]],
) -> None:
    """F5: plot_timeline 唯一写入函数——两条自动扩展链路共用，杜绝双写。"""
    timeline["plot_timeline"] = merge_timeline_events(_timeline_events(timeline), new_events)
    timeline_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")


def ensure_timeline_for_chapter(
    work_path: str | Path,
    chapter_no: int,
    model_config: Optional[Dict[str, Any]] = None,
    *,
    batch_size: int = 10,
    llm_fn: Optional[OutlineLLM] = None,
) -> Dict[str, Any]:
    """Ensure timelines.json has plot_timeline events for chapter_no."""
    work_dir = Path(work_path).expanduser().resolve()
    timeline_path = work_dir / "timelines.json"
    timeline = _read_timeline(timeline_path)

    existing = find_timeline_events(timeline, chapter_no)
    if existing:
        return {
            "generated": False,
            "chapter_no": chapter_no,
            "chapter_timeline_events": existing,
            "timeline_path": str(timeline_path),
        }

    total_chapters = _safe_int(timeline.get("total_chapters"), 50) or 50
    batch_size = max(int(batch_size or 10), 1)
    batch_start = max(int(chapter_no or 1), 1)
    batch_end = min(total_chapters, batch_start + batch_size - 1)

    response = _call_timeline_llm(
        timeline,
        batch_start,
        batch_end,
        model_config or {},
        anchor=_load_work_anchor(work_dir),
        llm_fn=llm_fn,
    )
    new_events = _extract_timeline_events(response)
    if not new_events:
        raise RuntimeError(f"Timeline guard produced no events for chapter {chapter_no}")

    write_plot_timeline_events(timeline_path, timeline, new_events)

    selected = find_timeline_events(timeline, chapter_no) or [
        event for event in new_events if _event_chapter(event) == int(chapter_no or 0)
    ]
    return {
        "generated": True,
        "chapter_no": chapter_no,
        "batch_start": batch_start,
        "batch_end": batch_end,
        "generated_count": len(new_events),
        "chapter_timeline_events": selected,
        "timeline_path": str(timeline_path),
    }


async def aensure_timeline_for_chapter(
    work_path: str | Path,
    chapter_no: int,
    model_config: Optional[Dict[str, Any]] = None,
    *,
    batch_size: int = 10,
    llm_fn: Optional[OutlineLLM] = None,
    async_llm_fn: Optional[AsyncOutlineLLM] = None,
) -> Dict[str, Any]:
    """Async variant of ensure_timeline_for_chapter."""
    work_dir = Path(work_path).expanduser().resolve()
    timeline_path = work_dir / "timelines.json"
    timeline = _read_timeline(timeline_path)

    existing = find_timeline_events(timeline, chapter_no)
    if existing:
        return {
            "generated": False,
            "chapter_no": chapter_no,
            "chapter_timeline_events": existing,
            "timeline_path": str(timeline_path),
        }

    total_chapters = _safe_int(timeline.get("total_chapters"), 50) or 50
    batch_size = max(int(batch_size or 10), 1)
    batch_start = max(int(chapter_no or 1), 1)
    batch_end = min(total_chapters, batch_start + batch_size - 1)

    response = await _acall_timeline_llm(
        timeline,
        batch_start,
        batch_end,
        model_config or {},
        anchor=_load_work_anchor(work_dir),
        llm_fn=llm_fn,
        async_llm_fn=async_llm_fn,
    )
    new_events = _extract_timeline_events(response)
    if not new_events:
        raise RuntimeError(f"Timeline guard produced no events for chapter {chapter_no}")

    write_plot_timeline_events(timeline_path, timeline, new_events)

    selected = find_timeline_events(timeline, chapter_no) or [
        event for event in new_events if _event_chapter(event) == int(chapter_no or 0)
    ]
    return {
        "generated": True,
        "chapter_no": chapter_no,
        "batch_start": batch_start,
        "batch_end": batch_end,
        "generated_count": len(new_events),
        "chapter_timeline_events": selected,
        "timeline_path": str(timeline_path),
    }


def ensure_chapter_plan(
    work_path: str | Path,
    chapter_no: int,
    model_config: Optional[Dict[str, Any]] = None,
    *,
    context: Optional[Dict[str, Any]] = None,
    batch_size: int = 10,
    outline_llm_fn: Optional[OutlineLLM] = None,
    timeline_llm_fn: Optional[OutlineLLM] = None,
) -> Dict[str, Any]:
    """Ensure both outline and timeline are ready, then inject context fields."""
    ctx = context if context is not None else {}
    outline_result = ensure_outline_for_chapter(
        work_path,
        chapter_no,
        model_config,
        batch_size=batch_size,
        llm_fn=outline_llm_fn,
    )
    timeline_result = ensure_timeline_for_chapter(
        work_path,
        chapter_no,
        model_config,
        batch_size=batch_size,
        llm_fn=timeline_llm_fn,
    )

    if outline_result.get("chapter_outline"):
        ctx["chapter_outline"] = outline_result["chapter_outline"]
    if outline_result.get("chapter_outline_item"):
        ctx["chapter_outline_item"] = outline_result["chapter_outline_item"]
        item_title = str(outline_result["chapter_outline_item"].get("title") or "").strip()
        if item_title and not ctx.get("chapter_title"):
            # WriterAgent falls back to a placeholder title ("新章节") when the
            # context carries no chapter_title — propagate the outline's title.
            ctx["chapter_title"] = item_title
    if timeline_result.get("chapter_timeline_events"):
        ctx["chapter_timeline_events"] = timeline_result["chapter_timeline_events"]
    ctx["_outline_guard"] = outline_result
    ctx["_timeline_guard"] = timeline_result
    return {
        "outline": outline_result,
        "timeline": timeline_result,
        "context": ctx,
    }


async def aensure_chapter_plan(
    work_path: str | Path,
    chapter_no: int,
    model_config: Optional[Dict[str, Any]] = None,
    *,
    context: Optional[Dict[str, Any]] = None,
    batch_size: int = 10,
    outline_llm_fn: Optional[OutlineLLM] = None,
    timeline_llm_fn: Optional[OutlineLLM] = None,
    outline_async_llm_fn: Optional[AsyncOutlineLLM] = None,
    timeline_async_llm_fn: Optional[AsyncOutlineLLM] = None,
) -> Dict[str, Any]:
    """Async variant of ensure_chapter_plan."""
    ctx = context if context is not None else {}
    outline_result, timeline_result = await asyncio.gather(
        aensure_outline_for_chapter(
            work_path,
            chapter_no,
            model_config,
            batch_size=batch_size,
            llm_fn=outline_llm_fn,
            async_llm_fn=outline_async_llm_fn,
        ),
        aensure_timeline_for_chapter(
            work_path,
            chapter_no,
            model_config,
            batch_size=batch_size,
            llm_fn=timeline_llm_fn,
            async_llm_fn=timeline_async_llm_fn,
        ),
    )

    if outline_result.get("chapter_outline"):
        ctx["chapter_outline"] = outline_result["chapter_outline"]
    if outline_result.get("chapter_outline_item"):
        ctx["chapter_outline_item"] = outline_result["chapter_outline_item"]
        item_title = str(outline_result["chapter_outline_item"].get("title") or "").strip()
        if item_title and not ctx.get("chapter_title"):
            # WriterAgent falls back to a placeholder title ("新章节") when the
            # context carries no chapter_title — propagate the outline's title.
            ctx["chapter_title"] = item_title
    if timeline_result.get("chapter_timeline_events"):
        ctx["chapter_timeline_events"] = timeline_result["chapter_timeline_events"]
    ctx["_outline_guard"] = outline_result
    ctx["_timeline_guard"] = timeline_result
    return {
        "outline": outline_result,
        "timeline": timeline_result,
        "context": ctx,
    }


def find_outline_item(outline: Dict[str, Any], chapter_no: int) -> Optional[Dict[str, Any]]:
    """Return the outline item matching chapter_no, if present."""
    target = int(chapter_no or 0)
    for item in _items(outline):
        if _item_order(item) == target:
            return item
    return None


def find_timeline_events(timeline: Dict[str, Any], chapter_no: int) -> List[Dict[str, Any]]:
    """Return plot timeline events matching chapter_no."""
    target = int(chapter_no or 0)
    return [event for event in _timeline_events(timeline) if _event_chapter(event) == target]


def merge_outline_items(existing: List[Dict[str, Any]], incoming: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge incoming items by chapter order and return sorted outline items."""
    merged: Dict[int, Dict[str, Any]] = {}
    unknown: List[Dict[str, Any]] = []
    for item in [*existing, *incoming]:
        order = _item_order(item)
        if order > 0:
            merged[order] = item
        else:
            unknown.append(item)
    return [merged[k] for k in sorted(merged)] + unknown


def _rebuild_volumes_from_items(
    items: List[Dict[str, Any]], previous_volumes: List[Any]
) -> List[Dict[str, Any]]:
    """按合并后的扁平 items 重建 v2 volumes，沿用旧卷的标题与简介。"""
    # 在 OutlineDoc 的内存态上回填旧卷元数据，再序列化——序列化期会给
    # 仍然为空的卷补 "第N卷"/自动汇总，若先序列化再回填就永远补不进旧卷名。
    doc = OutlineDoc.from_raw({"items": items})
    meta: Dict[int, Dict[str, str]] = {}
    for volume in previous_volumes:
        if not isinstance(volume, dict):
            continue
        index = _safe_int(volume.get("index"), 0)
        if index > 0:
            meta[index] = {
                "title": str(volume.get("title") or ""),
                "summary": str(volume.get("summary") or ""),
            }
    for vol in doc.volumes:
        old = meta.get(_safe_int(vol.index, 0))
        if not old:
            continue
        # 重建只从章节的 volume 文本推得出标题，简介只有旧卷里才有。
        if old["title"] and not str(vol.title or "").strip():
            vol.title = old["title"]
        if old["summary"] and not str(vol.summary or "").strip():
            vol.summary = old["summary"]
    return doc.to_dict().get("volumes") or []


def merge_outline_payload(existing: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """Merge a partial outline payload into the existing outline document."""
    if not isinstance(incoming, dict):
        return incoming
    incoming_items = _items(incoming)
    if not incoming_items:
        return incoming

    existing = existing if isinstance(existing, dict) else {}
    merged_items = merge_outline_items(_items(existing), incoming_items)
    payload = dict(existing)
    for key, value in incoming.items():
        if key not in {"items", "chapters"}:
            payload[key] = value
    payload.pop("chapters", None)
    payload["items"] = merged_items

    # volumes 是从 existing 原样带过来的，此刻已经过期：OutlineDoc.from_raw 一旦
    # 看到 volumes 就完全忽略 items，于是刚合并进来的新章节对所有 v2 读者不可见
    # （CLI 新增的章节在界面上凭空消失）。按合并后的 items 重建，保留卷标题/简介。
    if isinstance(payload.get("volumes"), list) and payload["volumes"]:
        payload["volumes"] = _rebuild_volumes_from_items(merged_items, payload["volumes"])

    max_order = max([_item_order(item) for item in merged_items] or [0])
    total_chapters = max(
        _safe_int(existing.get("total_chapters"), 0),
        _safe_int(incoming.get("total_chapters"), 0),
        len(merged_items),
        max_order,
    )
    if total_chapters > 0:
        payload["total_chapters"] = total_chapters
    return payload


def merge_timeline_events(existing: List[Dict[str, Any]], incoming: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge plot timeline events, preserving existing events and appending new chapters."""
    seen = set()
    merged: List[Dict[str, Any]] = []
    for event in [*existing, *incoming]:
        chapter = _event_chapter(event)
        key = (
            chapter,
            str(event.get("time") or ""),
            str(event.get("event") or event.get("title") or event.get("description") or ""),
        )
        if key in seen:
            continue
        seen.add(key)
        merged.append(event)
    return sorted(merged, key=lambda item: (_event_chapter(item) or 10**9, str(item.get("time") or "")))


def format_outline_item(item: Dict[str, Any]) -> str:
    """Format one outline item into compact prose for chapter writing."""
    if not isinstance(item, dict):
        return str(item or "")
    parts: List[str] = []
    order = _item_order(item)
    title = str(item.get("title") or item.get("name") or "").strip()
    if order or title:
        prefix = f"第{order}章" if order else ""
        parts.append(" ".join(p for p in [prefix, title] if p))
    for key, label in [
        ("summary", "概要"),
        ("public_goal", "本章公开目标"),
        ("allowed_reveal", "允许揭示"),
        ("forbidden_reveal", "禁止揭示"),
        ("hook", "结尾钩子"),
    ]:
        value = item.get(key)
        if isinstance(value, list):
            value = "、".join(str(v) for v in value if v)
        if value:
            parts.append(f"{label}：{value}")
    return "；".join(parts)


def _read_outline(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"total_chapters": 50, "items": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"total_chapters": 50, "items": []}
    if isinstance(data, list):
        return {"total_chapters": 50, "items": data}
    return data if isinstance(data, dict) else {"total_chapters": 50, "items": []}


def _read_timeline(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"public_history": [], "plot_timeline": [], "hidden_history_notes": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"public_history": [], "plot_timeline": [], "hidden_history_notes": []}
    if isinstance(data, list):
        return {"public_history": [], "plot_timeline": data, "hidden_history_notes": []}
    return data if isinstance(data, dict) else {"public_history": [], "plot_timeline": [], "hidden_history_notes": []}


def _items(outline: Dict[str, Any]) -> List[Dict[str, Any]]:
    # 新嵌套结构：展开 volumes[].chapters
    volumes = outline.get("volumes")
    if isinstance(volumes, list) and volumes:
        flat: List[Dict[str, Any]] = []
        for v in volumes:
            if isinstance(v, dict):
                flat.extend(c for c in (v.get("chapters") or []) if isinstance(c, dict))
        return flat
    items = outline.get("items") or outline.get("chapters") or []
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _timeline_events(timeline: Dict[str, Any]) -> List[Dict[str, Any]]:
    events = timeline.get("plot_timeline") or timeline.get("items") or []
    return [event for event in events if isinstance(event, dict)] if isinstance(events, list) else []


def _extract_items(response: str) -> List[Dict[str, Any]]:
    data = extract_json(response)
    if isinstance(data, list):
        raw_items = data
    elif isinstance(data, dict):
        raw_items = data.get("items") or data.get("chapters") or []
    else:
        raw_items = []
    return [item for item in raw_items if isinstance(item, dict)]


def _extract_timeline_events(response: str) -> List[Dict[str, Any]]:
    data = extract_json(response)
    if isinstance(data, list):
        raw_events = data
    elif isinstance(data, dict):
        raw_events = data.get("plot_timeline") or data.get("items") or data.get("events") or []
    else:
        raw_events = []
    return [event for event in raw_events if isinstance(event, dict)]


def _call_outline_llm(
    outline: Dict[str, Any],
    batch_start: int,
    batch_end: int,
    model_config: Dict[str, Any],
    *,
    anchor: str = "",
    llm_fn: Optional[OutlineLLM],
) -> str:
    system, user = _outline_prompt_parts(outline, batch_start, batch_end, anchor)
    if llm_fn:
        return llm_fn(system, user)

    from .core.llm import complete

    return complete(
        system=system,
        user=user,
        provider=model_config.get("provider", "qwen_openai_compatible"),
        api_key=model_config.get("api_key", ""),
        base_url=model_config.get("base_url", ""),
        model=model_config.get("model", ""),
        chat_path=model_config.get("chat_path", ""),
        anthropic_version=model_config.get("anthropic_version", "2023-06-01"),
        temperature=float(model_config.get("temperature", 0.7) or 0.7),
        max_tokens=int(model_config.get("max_tokens", 4500) or 4500),
        proxy=model_config.get("proxy", ""),
        timeout=int(model_config.get("timeout", 240) or 240),
    )


async def _acall_outline_llm(
    outline: Dict[str, Any],
    batch_start: int,
    batch_end: int,
    model_config: Dict[str, Any],
    *,
    anchor: str = "",
    llm_fn: Optional[OutlineLLM],
    async_llm_fn: Optional[AsyncOutlineLLM],
) -> str:
    system, user = _outline_prompt_parts(outline, batch_start, batch_end, anchor)
    if async_llm_fn:
        return await async_llm_fn(system, user)
    if llm_fn:
        return await asyncio.to_thread(llm_fn, system, user)

    from .core.llm import async_complete

    return await async_complete(
        system=system,
        user=user,
        provider=model_config.get("provider", "qwen_openai_compatible"),
        api_key=model_config.get("api_key", ""),
        base_url=model_config.get("base_url", ""),
        model=model_config.get("model", ""),
        chat_path=model_config.get("chat_path", ""),
        anthropic_version=model_config.get("anthropic_version", "2023-06-01"),
        temperature=float(model_config.get("temperature", 0.7) or 0.7),
        max_tokens=int(model_config.get("max_tokens", 4500) or 4500),
        proxy=model_config.get("proxy", ""),
        timeout=int(model_config.get("timeout", 240) or 240),
    )


def _call_timeline_llm(
    timeline: Dict[str, Any],
    batch_start: int,
    batch_end: int,
    model_config: Dict[str, Any],
    *,
    anchor: str = "",
    llm_fn: Optional[OutlineLLM],
) -> str:
    system, user = _timeline_prompt_parts(timeline, batch_start, batch_end, anchor)
    if llm_fn:
        return llm_fn(system, user)

    from .core.llm import complete

    return complete(
        system=system,
        user=user,
        provider=model_config.get("provider", "qwen_openai_compatible"),
        api_key=model_config.get("api_key", ""),
        base_url=model_config.get("base_url", ""),
        model=model_config.get("model", ""),
        chat_path=model_config.get("chat_path", ""),
        anthropic_version=model_config.get("anthropic_version", "2023-06-01"),
        temperature=float(model_config.get("temperature", 0.65) or 0.65),
        max_tokens=int(model_config.get("max_tokens", 4500) or 4500),
        proxy=model_config.get("proxy", ""),
        timeout=int(model_config.get("timeout", 240) or 240),
    )


async def _acall_timeline_llm(
    timeline: Dict[str, Any],
    batch_start: int,
    batch_end: int,
    model_config: Dict[str, Any],
    *,
    anchor: str = "",
    llm_fn: Optional[OutlineLLM],
    async_llm_fn: Optional[AsyncOutlineLLM],
) -> str:
    system, user = _timeline_prompt_parts(timeline, batch_start, batch_end, anchor)
    if async_llm_fn:
        return await async_llm_fn(system, user)
    if llm_fn:
        return await asyncio.to_thread(llm_fn, system, user)

    from .core.llm import async_complete

    return await async_complete(
        system=system,
        user=user,
        provider=model_config.get("provider", "qwen_openai_compatible"),
        api_key=model_config.get("api_key", ""),
        base_url=model_config.get("base_url", ""),
        model=model_config.get("model", ""),
        chat_path=model_config.get("chat_path", ""),
        anthropic_version=model_config.get("anthropic_version", "2023-06-01"),
        temperature=float(model_config.get("temperature", 0.65) or 0.65),
        max_tokens=int(model_config.get("max_tokens", 4500) or 4500),
        proxy=model_config.get("proxy", ""),
        timeout=int(model_config.get("timeout", 240) or 240),
    )


def _outline_prompt_parts(outline: Dict[str, Any], batch_start: int, batch_end: int, anchor: str = "") -> tuple[str, str]:
    return (
        "你是长篇小说章节细纲规划师。只输出 JSON 对象，不要解释，不要 Markdown。"
        "隐藏真相只能作为幕后规划约束，未到揭示章节不得提前明说。",
        _build_outline_prompt(outline, batch_start, batch_end, anchor),
    )


def _timeline_prompt_parts(timeline: Dict[str, Any], batch_start: int, batch_end: int, anchor: str = "") -> tuple[str, str]:
    return (
        "你是长篇小说剧情时间线规划师。只输出 JSON 对象，不要解释，不要 Markdown。"
        "只规划读者可见或即将可见的剧情时间线，不把隐藏真相写成读者已知。",
        _build_timeline_prompt(timeline, batch_start, batch_end, anchor),
    )


def _build_outline_prompt(outline: Dict[str, Any], batch_start: int, batch_end: int, anchor: str = "") -> str:
    existing_items = _items(outline)
    recent = existing_items[-8:]
    total = _safe_int(outline.get("total_chapters"), 50) or 50
    arc = str(outline.get("arc_overview") or "")[:1200]
    volumes = outline.get("volumes") or []
    anchor_block = f"{anchor}\n" if anchor else ""
    return f"""
{anchor_block}当前全书目标章节数：{total}
当前总纲：{arc}
卷级规划：{json.dumps(volumes, ensure_ascii=False)[:2000]}
已有最近章节细纲：{json.dumps(recent, ensure_ascii=False)[:3000]}

请补写第{batch_start}-{batch_end}章细纲，输出 JSON：
{{
  "items": [
    {{
      "order": {batch_start},
      "title": "第{batch_start}章 ...",
      "summary": "...",
      "public_goal": "...",
      "allowed_reveal": ["..."],
      "forbidden_reveal": ["..."],
      "hook": "..."
    }}
  ]
}}

要求：
- 必须覆盖第{batch_start}-{batch_end}章，每章一条。
- order 必须是整数章号（全书连续，从 {batch_start} 起递增），禁止用中文数字或字符串。
- 每章 summary 不超过 80 字。
- public_goal 写本章台前目标，不写幕后真相说明。
- allowed_reveal 只写本章允许读者知道的表层信息。
- forbidden_reveal 写本章禁止提前揭露的隐藏真相。
- hook 写章节末尾推进点。
""".strip()


def _build_timeline_prompt(timeline: Dict[str, Any], batch_start: int, batch_end: int, anchor: str = "") -> str:
    recent = _timeline_events(timeline)[-12:]
    public_history = timeline.get("public_history") or []
    anchor_block = f"{anchor}\n" if anchor else ""
    return f"""
{anchor_block}公开历史摘要：{json.dumps(public_history, ensure_ascii=False)[:1800]}
已有最近剧情时间线：{json.dumps(recent, ensure_ascii=False)[:3000]}

请补写第{batch_start}-{batch_end}章剧情时间线，输出 JSON：
{{
  "plot_timeline": [
    {{
      "chapter": {batch_start},
      "time": "相对时间或具体日期",
      "event": "本章读者可见的关键事件",
      "visible_to_reader": true
    }}
  ]
}}

要求：
- 必须覆盖第{batch_start}-{batch_end}章，每章至少一条。
- 只写公开剧情事件、行动结果、人物状态变化。
- 不要把隐藏世界观、终极真相、幕后解释写成读者已知。
- event 不超过 60 字。
""".strip()


_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}


_CN_UNITS = {"十": 10, "百": 100, "千": 1000}


def _cn_to_int(text: str) -> int:
    """把中文数字（第一章/第二十一/第一百零五）转成 int，失败返回 0。支持到万。"""
    text = text.strip()
    if not text:
        return 0
    total = 0       # 已结算的万以下部分
    num = 0         # 当前待结算的个位数字
    for ch in text:
        if ch in _CN_DIGITS:
            num = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            total += (num or 1) * _CN_UNITS[ch]
            num = 0
        elif ch == "万":
            total = (total + num) * 10000
            num = 0
        else:
            return 0
    return total + num


def _item_order(item: Dict[str, Any]) -> int:
    for key in ("order", "chapter", "chapter_id", "index"):
        value = item.get(key)
        parsed = _safe_int(value, 0)
        if parsed > 0:
            return parsed
    title = str(item.get("title") or item.get("name") or "")
    match = re.search(r"第\s*(\d+)\s*章", title)
    if match:
        return int(match.group(1))
    # 中文数字章节号：第一章 / 第二十章 / 第一百零五章
    cn_match = re.search(r"第\s*([零一二两三四五六七八九十百千]+)\s*章", title)
    if cn_match:
        return _cn_to_int(cn_match.group(1))
    return 0


def _event_chapter(event: Dict[str, Any]) -> int:
    for key in ("chapter", "chapter_id", "order", "index"):
        parsed = _safe_int(event.get(key), 0)
        if parsed > 0:
            return parsed
    return 0


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if value in (None, ""):
            return default
        if isinstance(value, (int, float)):
            return int(value)
        text = str(value).strip()
        if text.isdigit():
            return int(text)
        match = re.search(r"\d+", text)
        if match:
            return int(match.group(0))
    except Exception:
        return default
    return default
