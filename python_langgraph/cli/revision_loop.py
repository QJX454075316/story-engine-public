"""Automatic review-queue based chapter revision loop."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .exporter import load_export_chapters
from .quality_dashboard import score_chapter
from .quality_history import load_quality_history, record_chapter_quality
from ..core.storage import write_file
from ..core.workspace_lock import WorkspaceLock

RewriteFn = Callable[[Dict[str, Any], str, Dict[str, Any]], str]
ScoreFn = Callable[[Dict[str, Any]], Dict[str, Any]]


def run_revision_loop(
    work_path: str | Path,
    rewrite_fn: RewriteFn,
    score_fn: Optional[ScoreFn] = None,
    max_chapters: int = 3,
) -> Dict[str, Any]:
    """Revise chapters from the quality review queue, accepting only score improvements."""
    root = Path(work_path).expanduser().resolve()
    with WorkspaceLock(root, owner="revision_loop"):
        return _run_revision_loop_locked(root, rewrite_fn, score_fn=score_fn, max_chapters=max_chapters)


def _run_revision_loop_locked(
    root: Path,
    rewrite_fn: RewriteFn,
    score_fn: Optional[ScoreFn] = None,
    max_chapters: int = 3,
) -> Dict[str, Any]:
    history = load_quality_history(root)
    queue = list(history.get("review_queue") or [])[:max(1, int(max_chapters or 1))]
    chapters = {int(ch.get("_sort_order") or 0): ch for ch in load_export_chapters(root)}
    scorer = score_fn or _default_score
    items = []
    accepted = rejected = skipped = 0

    for quality in queue:
        chapter_id = int(quality.get("chapter_id") or 0)
        chapter = chapters.get(chapter_id)
        if not chapter:
            skipped += 1
            items.append({"chapter_id": chapter_id, "status": "skipped", "reason": "chapter_missing"})
            continue

        old_score = int(quality.get("score") or 0)
        instruction = _revision_instruction(quality)
        original_content = str(chapter.get("content") or "")
        revised_content = str(rewrite_fn(chapter, instruction, quality) or "").strip()
        if not revised_content or revised_content == original_content:
            rejected += 1
            items.append({"chapter_id": chapter_id, "status": "rejected", "old_score": old_score, "new_score": old_score, "reason": "empty_or_unchanged"})
            continue

        revised_chapter = dict(chapter)
        revised_chapter["content"] = revised_content
        new_quality = dict(scorer(revised_chapter) or {})
        new_quality.setdefault("chapter_id", chapter_id)
        new_score = int(new_quality.get("score") or 0)
        if new_score <= old_score:
            rejected += 1
            items.append({"chapter_id": chapter_id, "status": "rejected", "old_score": old_score, "new_score": new_score, "reason": "score_not_improved"})
            continue

        path = root / "chapters" / str(chapter.get("_file_name") or "")
        _backup_chapter(root, path, chapter_id)
        saved = _chapter_json_for_save(path)
        saved["content"] = revised_content
        saved["updatedAt"] = datetime.now().isoformat(timespec="seconds")
        write_file(path, saved)
        record_chapter_quality(root, new_quality)
        accepted += 1
        items.append({"chapter_id": chapter_id, "status": "accepted", "old_score": old_score, "new_score": new_score})

    return {
        "accepted_count": accepted,
        "rejected_count": rejected,
        "skipped_count": skipped,
        "items": items,
    }


def _default_score(chapter: Dict[str, Any]) -> Dict[str, Any]:
    score = score_chapter(chapter).to_dict()
    return {
        "chapter_id": score.get("chapter_order"),
        "score": score.get("score"),
        "grade": score.get("grade"),
        "review_required": int(score.get("score") or 0) < 80 or bool(score.get("issues")),
        "review_reasons": [str(item.get("message") or item.get("code") or "") for item in score.get("issues") or []][:5],
    }


def _revision_instruction(quality: Dict[str, Any]) -> str:
    reasons = "；".join(str(item) for item in (quality.get("review_reasons") or [])[:5])
    return (
        "只修复质量问题，不改变本章事实、线索顺序、人物关系和结尾钩子。"
        "删除抽象总结句，补足人物动作、对话、记忆和感官细节。"
        + (f"重点问题：{reasons}" if reasons else "")
    )


def _backup_chapter(root: Path, path: Path, chapter_id: int) -> None:
    backup_dir = root / ".novel" / "revisions"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"chapter_{chapter_id:03d}_before_{stamp}.json"
    if path.exists():
        backup_path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")


def _chapter_json_for_save(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}
