"""Persisted chapter quality history for long-form writing runs."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from ..core.storage import read_file_safe, write_file

SCHEMA_VERSION = "1.0"


def quality_history_path(work_path: str | Path) -> Path:
    return Path(work_path).expanduser().resolve() / ".novel" / "chapter_quality.json"


def load_quality_history(work_path: str | Path) -> Dict[str, Any]:
    data = read_file_safe(quality_history_path(work_path)) or {}
    if data.get("schema_version") != SCHEMA_VERSION:
        data["schema_version"] = SCHEMA_VERSION
    chapters = [_normalize_quality(item) for item in (data.get("chapters") or [])]
    chapters = [item for item in chapters if item.get("chapter_id")]
    return _build_history(chapters)


def record_chapter_quality(work_path: str | Path, quality: Dict[str, Any]) -> Dict[str, Any]:
    item = _normalize_quality(quality)
    if not item.get("chapter_id"):
        return load_quality_history(work_path)

    existing = load_quality_history(work_path).get("chapters") or []
    replaced = False
    chapters: List[Dict[str, Any]] = []
    for old in existing:
        if int(old.get("chapter_id") or 0) == int(item["chapter_id"]):
            chapters.append(item)
            replaced = True
        else:
            chapters.append(old)
    if not replaced:
        chapters.append(item)
    history = _build_history(chapters)
    # F7: 完结门禁——未完结（缺章/时间线未覆盖/主线未收口）在报告顶部标注
    try:
        from ..world.completion_gate import assess_completion

        history["completion"] = assess_completion(str(work_path))
    except Exception:
        pass
    write_file(quality_history_path(work_path), history)
    return history


def _normalize_quality(quality: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(quality or {})
    humanization = data.get("humanization") or {}
    issues = humanization.get("issues")
    issue_count = len(issues) if isinstance(issues, list) else _safe_int(data.get("humanization_issue_count"))
    return {
        "chapter_id": _safe_int(data.get("chapter_id")),
        "score": _safe_int(data.get("score")),
        "grade": str(data.get("grade") or _grade(_safe_int(data.get("score")))),
        "review_required": bool(data.get("review_required")),
        "review_reasons": list(data.get("review_reasons") or [])[:5],
        "humanization_score": _safe_int(humanization.get("score") or data.get("humanization_score")),
        "humanization_issue_count": issue_count,
        "char_count": _safe_int(data.get("char_count")),
        "word_count": _safe_int(data.get("word_count")),
        "updated_at": str(data.get("updated_at") or datetime.now().isoformat(timespec="seconds")),
    }


def _build_history(chapters: List[Dict[str, Any]]) -> Dict[str, Any]:
    ordered = sorted(chapters, key=lambda item: int(item.get("chapter_id") or 0))
    scores = [int(item.get("score") or 0) for item in ordered]
    weakest = min(ordered, key=lambda item: int(item.get("score") or 0), default={})
    review_queue = sorted(
        [item for item in ordered if item.get("review_required")],
        key=lambda item: (int(item.get("score") or 0), int(item.get("chapter_id") or 0)),
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "summary": {
            "chapter_count": len(ordered),
            "average_score": round(sum(scores) / len(scores), 1) if scores else 0,
            "review_required_count": len(review_queue),
            "weakest_chapter": int(weakest.get("chapter_id") or 0),
            "weakest_score": int(weakest.get("score") or 0),
        },
        "review_queue": review_queue,
        "chapters": ordered,
    }


def _grade(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "E"


def _safe_int(value: Any) -> int:
    try:
        if value in (None, ""):
            return 0
        return int(value)
    except (TypeError, ValueError):
        return 0
