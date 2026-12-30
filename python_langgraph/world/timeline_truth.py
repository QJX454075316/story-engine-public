"""F5: 时间线单一真相源（plot_timeline）+ 章级时间锚工具。

test11 根因3：timelines.json 双体系——events 用「第N天」（仅覆盖 4 天），
plot_timeline 用「辐射季前第N天」倒数日（40 章全覆盖），二者互斥且
plot_timeline 从无注入路径。声明 plot_timeline 为章级时间唯一真相源。

- load_chapter_plot_entries: 读某章的 plot_timeline 条目（注入侧回退用）
- check_timeline_consistency: 一次性校验——检测双体系历法冲突并报告，
  不静默改数据（可 python3 -m python_langgraph.world.timeline_truth <work_path>）
- check_chapter_time_anchor_conflict: 章级校验——正文出现大时间跳跃
  （如「三年后」）而 plot_timeline 是日级历法 → 告警（进 F6 评分）
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

# 历法粒度模式（用于双体系检测：取各自主导模式比对）
_CALENDAR_PATTERNS = [
    ("countdown_day", re.compile(r"[前后]第?\d+[天日]")),
    ("plain_day", re.compile(r"^第\d+[天日]$")),
    ("season_day", re.compile(r"季第?\d+[天日]")),
    ("year", re.compile(r"\d+年")),
]

# 大时间跳跃标记（正文）
_BIG_JUMP = re.compile(
    r"[一两二三四五六七八九十百千数几多]+\s*年(?:后|之后|过去)"
    r"|[一两二三四五六七八九十数几多]+个月(?:后|之后)"
)

# plot 时间为日级粒度的判定
_DAY_GRANULARITY = re.compile(r"第?\d+[天日]")


def _read_timeline(work_path: str) -> Dict[str, Any]:
    path = Path(work_path).expanduser().resolve() / "timelines.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if isinstance(data, list):
        return data[0] if data and isinstance(data[0], dict) else {}
    return data if isinstance(data, dict) else {}


def load_chapter_plot_entries(work_path: str, chapter_no: Any) -> List[Dict[str, Any]]:
    """某章的 plot_timeline 条目（章级时间唯一真相源）。"""
    try:
        chapter = int(chapter_no or 0)
    except (TypeError, ValueError):
        return []
    if chapter <= 0:
        return []
    timeline = _read_timeline(work_path)
    entries = timeline.get("plot_timeline")
    if not isinstance(entries, list):
        return []
    result = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        try:
            if int(entry.get("chapter") or 0) == chapter:
                result.append(entry)
        except (TypeError, ValueError):
            continue
    return result


def _dominant_calendar(times: List[str]) -> str:
    counts: Dict[str, int] = {}
    for value in times:
        value = str(value or "").strip()
        if not value:
            continue
        for name, pattern in _CALENDAR_PATTERNS:
            if pattern.search(value):
                counts[name] = counts.get(name, 0) + 1
                break
        else:
            counts["other"] = counts.get("other", 0) + 1
    if not counts:
        return ""
    return max(counts.items(), key=lambda kv: kv[1])[0]


def check_timeline_consistency(timeline: Dict[str, Any]) -> Dict[str, Any]:
    """检测 events 与 plot_timeline 历法双体系冲突；只报告不改数据。"""
    timeline = timeline or {}
    events = timeline.get("events") or []
    plot = timeline.get("plot_timeline") or []
    event_times = [e.get("time") for e in events if isinstance(e, dict)]
    plot_times = [e.get("time") for e in plot if isinstance(e, dict)]

    events_calendar = _dominant_calendar(event_times)
    plot_calendar = _dominant_calendar(plot_times)

    issues: List[Dict[str, Any]] = []
    conflict = bool(
        events_calendar and plot_calendar and events_calendar != plot_calendar
    )
    if conflict:
        issues.append({
            "code": "timeline_dual_system",
            "message": (
                f"events 历法（{events_calendar}，如 {event_times[0] if event_times else '?'}）"
                f"与 plot_timeline 历法（{plot_calendar}，如 {plot_times[0] if plot_times else '?'}）"
                "不一致；plot_timeline 为章级时间唯一真相源，events 的 time 应引用同一历法"
            ),
        })

    covered = set()
    for entry in plot:
        if not isinstance(entry, dict):
            continue
        try:
            chapter = int(entry.get("chapter") or 0)
        except (TypeError, ValueError):
            continue
        if chapter > 0:
            covered.add(chapter)

    return {
        "dual_system_conflict": conflict,
        "events_calendar": events_calendar,
        "plot_calendar": plot_calendar,
        "events_count": len(events),
        "plot_count": len(plot),
        "plot_chapter_coverage": sorted(covered),
        "issues": issues,
    }


def check_chapter_time_anchor_conflict(
    chapter_text: str, plot_time: str
) -> List[Dict[str, Any]]:
    """正文时间标记与本章 plot_timeline 时间冲突检测（只告警）。"""
    text = str(chapter_text or "")
    plot_time = str(plot_time or "").strip()
    if not text or not plot_time:
        return []
    # 只有当真相源为日级粒度时，"N年后/N个月后"才构成冲突
    if not _DAY_GRANULARITY.search(plot_time):
        return []
    issues = []
    for m in _BIG_JUMP.finditer(text):
        start = max(0, m.start() - 20)
        end = min(len(text), m.end() + 20)
        issues.append({
            "code": "timeline_anchor_conflict",
            "message": (
                f"正文出现大时间跳跃「{m.group(0)}」，与本章时间锚"
                f"「{plot_time}」（日级历法）冲突"
            ),
            "evidence": text[start:end],
            "plot_time": plot_time,
        })
        if len(issues) >= 3:
            break
    return issues


def main(argv: List[str] = None) -> int:
    """一次性校验入口：python3 -m python_langgraph.world.timeline_truth <work_path>"""
    import sys

    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print("用法: python3 -m python_langgraph.world.timeline_truth <work_path>")
        return 2
    timeline = _read_timeline(args[0])
    report = check_timeline_consistency(timeline)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["dual_system_conflict"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
