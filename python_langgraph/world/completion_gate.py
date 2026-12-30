"""F7: 全书完结门禁（离线判定，不调 LLM）。

test11 根因：40 项大纲只产出 39 章（403 中断），任务落"完成"态，
第 40 章静默缺失且无任何提示。

完结判定 = 大纲章节项全部有对应章节
         + plot_timeline 覆盖至最后一章
         + 主线 plot 状态非 open（可注入；未知时不阻断但标注 unknown）
不满足 → 状态"未完结"，质量报告顶部标注「断尾风险：缺第 N 章」。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _read_json(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _flatten_outline_items(outline: Any) -> List[Dict[str, Any]]:
    """兼容 v2（volumes→chapters）与 flat（items/chapters）两种大纲 schema。"""
    if outline is None:
        return []
    if isinstance(outline, list):
        return [item for item in outline if isinstance(item, dict)]
    if not isinstance(outline, dict):
        return []
    volumes = outline.get("volumes")
    if isinstance(volumes, list) and volumes:
        flat: List[Dict[str, Any]] = []
        for volume in volumes:
            if isinstance(volume, dict):
                flat.extend(
                    c for c in (volume.get("chapters") or []) if isinstance(c, dict)
                )
        if flat:
            return flat
    items = outline.get("items") or outline.get("chapters") or []
    return [item for item in items if isinstance(item, dict)]


def assess_completion(
    work_path: str,
    mainline_open: Optional[bool] = None,
) -> Dict[str, Any]:
    """作品完结判定。mainline_open=None 表示主线状态未知（不阻断）。"""
    work = Path(str(work_path)).expanduser().resolve()

    outline_items = _flatten_outline_items(_read_json(work / "outline.json"))
    outline_total = len(outline_items)

    chapter_orders = set()
    chapters_dir = work / "chapters"
    if chapters_dir.exists():
        for file_path in chapters_dir.glob("*.json"):
            data = _read_json(file_path)
            if isinstance(data, dict):
                try:
                    order = int(data.get("order") or 0)
                except (TypeError, ValueError):
                    continue
                if order > 0:
                    chapter_orders.add(order)

    missing = (
        [i for i in range(1, outline_total + 1) if i not in chapter_orders]
        if outline_total else []
    )

    from .timeline_truth import _read_timeline, check_timeline_consistency

    timeline_report = check_timeline_consistency(_read_timeline(str(work)))
    coverage = timeline_report.get("plot_chapter_coverage") or []
    plot_covers_end = bool(outline_total and coverage and max(coverage) >= outline_total)

    complete = (
        outline_total > 0
        and not missing
        and plot_covers_end
        and mainline_open is not True
    )

    banner = ""
    if missing:
        shown = "、".join(str(n) for n in missing[:5])
        suffix = "等" if len(missing) > 5 else ""
        banner = f"断尾风险：缺第{shown}{suffix}章"
    elif outline_total and not plot_covers_end:
        banner = f"断尾风险：plot_timeline 未覆盖到第{outline_total}章"
    elif mainline_open is True:
        banner = "主线剧情仍处 open 状态，未满足完结条件"

    return {
        "complete": complete,
        "outline_total": outline_total,
        "chapter_count": len(chapter_orders),
        "missing_chapters": missing,
        "plot_timeline_covers_end": plot_covers_end,
        "mainline_status": (
            "unknown" if mainline_open is None
            else ("open" if mainline_open else "closed")
        ),
        "banner": banner,
    }
