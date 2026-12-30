"""Chapter-level quality scoring and dashboard helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .exporter import load_export_chapters
from .quality_history import load_quality_history
from .quality import QualityIssue, check_export_quality
from ..writing.humanization_check import HumanizationCheck


@dataclass
class ChapterQualityScore:
    chapter_order: int
    title: str
    score: int
    char_count: int
    issue_count: int = 0
    issues: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def grade(self) -> str:
        if self.score >= 90:
            return "A"
        if self.score >= 80:
            return "B"
        if self.score >= 70:
            return "C"
        if self.score >= 60:
            return "D"
        return "E"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chapter_order": self.chapter_order,
            "title": self.title,
            "score": self.score,
            "grade": self.grade,
            "char_count": self.char_count,
            "issue_count": self.issue_count,
            "issues": self.issues,
        }


def score_chapter(
    chapter: Dict[str, Any],
    quality_issues: Optional[List[QualityIssue]] = None,
) -> ChapterQualityScore:
    order = _safe_int(chapter.get("_sort_order") or chapter.get("order") or chapter.get("chapter_id"))
    title = str(chapter.get("title") or f"第{order}章")
    content = str(chapter.get("content") or "")
    issues = [
        issue for issue in (quality_issues or [])
        if issue.chapter_order == order
    ]
    score = 100
    issue_dicts: List[Dict[str, Any]] = []
    for issue in issues:
        score -= 18 if issue.level == "error" else 7
        issue_dicts.append(issue.to_dict())

    human = HumanizationCheck().inspect(content)
    if human.issues:
        score -= max(0, 100 - human.score) // 2
        for issue in human.issues:
            issue_dicts.append({
                "level": "warning",
                "code": f"humanization_{issue.type}",
                "message": issue.description,
                "chapter_order": order,
                "chapter_title": title,
                "file_name": chapter.get("_file_name", ""),
            })

    score = max(0, min(100, score))
    return ChapterQualityScore(
        chapter_order=order,
        title=title,
        score=score,
        char_count=len(content.strip()),
        issue_count=len(issue_dicts),
        issues=issue_dicts,
    )


def build_quality_dashboard(work_path: str, min_chars: int = 2400) -> Dict[str, Any]:
    work_dir = Path(work_path).expanduser().resolve()
    chapters = load_export_chapters(work_dir)
    report = check_export_quality(str(work_dir), chapters, min_chars=min_chars)
    history = load_quality_history(work_dir)
    scores = [
        score_chapter(chapter, report.issues).to_dict()
        for chapter in chapters
    ]
    avg = round(sum(item["score"] for item in scores) / len(scores), 1) if scores else 0
    weakest = sorted(scores, key=lambda item: item["score"])[:5]
    return {
        "chapter_count": len(chapters),
        "average_score": avg,
        "passed": report.passed,
        "error_count": len(report.errors),
        "warning_count": len(report.warnings),
        "scores": scores,
        "weakest": weakest,
        "history_summary": history.get("summary") or {},
        "review_queue": list(history.get("review_queue") or []),
        "quality_report": report.to_dict(),
    }


def format_quality_dashboard(dashboard: Dict[str, Any], limit: int = 12) -> str:
    lines = [
        f"章节质量仪表盘：{dashboard.get('chapter_count', 0)}章，均分 {dashboard.get('average_score', 0)}",
        f"问题：error={dashboard.get('error_count', 0)} warning={dashboard.get('warning_count', 0)}",
    ]
    for item in (dashboard.get("scores") or [])[:limit]:
        lines.append(
            f"- 第{item.get('chapter_order')}章《{item.get('title')}》 "
            f"{item.get('score')}/100 {item.get('grade')} "
            f"({item.get('char_count')}字, issues={item.get('issue_count')})"
        )
    if len(dashboard.get("scores") or []) > limit:
        lines.append(f"- 还有 {len(dashboard.get('scores') or []) - limit} 章未显示")
    weakest = dashboard.get("weakest") or []
    if weakest:
        lines.append("最需要复查：")
        for item in weakest[:3]:
            lines.append(f"- 第{item.get('chapter_order')}章 {item.get('score')}/100")
    review_queue = dashboard.get("review_queue") or []
    if review_queue:
        lines.append("待复查队列：")
        for item in review_queue[:limit]:
            reasons = "；".join(str(reason) for reason in (item.get("review_reasons") or [])[:2])
            suffix = f" - {reasons}" if reasons else ""
            lines.append(
                f"- 第{item.get('chapter_id')}章 {item.get('score')}/100 {item.get('grade') or ''}{suffix}"
            )
    return "\n".join(lines)


def _safe_int(value: Any) -> int:
    try:
        if value in (None, ""):
            return 0
        text = str(value).strip()
        if text.isdigit():
            return int(text)
        import re
        match = re.search(r"\d+", text)
        return int(match.group(0)) if match else 0
    except (TypeError, ValueError):
        return 0
