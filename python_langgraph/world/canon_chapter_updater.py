"""Chapter text execution and validation for Canon OS.

This module owns the post-writing transition from prose to Canon OS state:
detecting which planned facts/clues/questions were actually expressed,
checking disclosure violations, and scoring execution against the chapter's
Canon plan.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .canon_matcher import CanonTextMatcher
from .canon_models import CanonUpdate


def _now() -> str:
    return datetime.now().isoformat()


class CanonChapterUpdater:
    """Apply deterministic chapter-text updates to a Canon OS state object."""

    def __init__(self, canon: Any) -> None:
        self.canon = canon
        self.matcher = getattr(canon, "matcher", None) or CanonTextMatcher()

    def mark_from_chapter_text(
        self,
        chapter: int,
        text: str,
        character_names: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        """Best-effort deterministic state update after a chapter is written."""
        canon = self.canon
        text = text or ""
        character_names = list(character_names or [])
        update = CanonUpdate(chapter=chapter)

        for node in canon.due_nodes(chapter) + canon.overdue_nodes(chapter):
            public = node.public_surface or node.actual_canon
            candidates = self.matcher.candidate_fragments(
                node.title,
                node.public_surface,
                public,
                node.actual_canon if node.status != "hidden" else "",
            )
            evidence = self.matcher.match_text_evidence(text, candidates)
            if evidence:
                node.status = "disclosed"
                node.disclosure_progress = max(node.disclosure_progress, 100.0)
                node.reader_knowledge = max(node.reader_knowledge, 80.0)
                node.updated_at = _now()
                knowledge = canon.update_knowledge(
                    node.id, "reader", "reader", node.reader_knowledge,
                    public[:120], 70.0, chapter, "partial",
                )
                update.revealed_nodes.append(node.id)
                update.reader_knowledge_delta.append(knowledge.to_dict())
                update.evidence.setdefault("revealed_nodes", []).append({
                    "canon_id": node.id,
                    **evidence,
                })
                for name in character_names:
                    if self.matcher.character_near_evidence(text, name, evidence):
                        char_knowledge = canon.update_knowledge(
                            node.id,
                            "character",
                            name,
                            min(100.0, max(40.0, node.reader_knowledge)),
                            public[:120],
                            55.0,
                            chapter,
                            "partial",
                        )
                        update.character_knowledge_delta.append(char_knowledge.to_dict())
                        update.evidence.setdefault("character_knowledge", []).append({
                            "canon_id": node.id,
                            "holder_id": name,
                            "match_type": "near_reveal_evidence",
                            "source_probe": evidence.get("probe"),
                        })
                for plan in canon.reveal_plans.values():
                    if plan.canon_id == node.id and plan.is_due(chapter):
                        plan.status = "completed"
                        plan.updated_at = _now()

        for task in canon.due_tasks(chapter) + canon.overdue_tasks(chapter):
            evidence = self.matcher.match_text_evidence(
                text,
                self.matcher.candidate_fragments(task.content),
                min_overlap=0.7,
            )
            if evidence:
                task.status = "paid_off"
                task.payoff_chapter = chapter
                task.payoff_content = task.content[:160]
                task.updated_at = _now()
                update.paid_off_clues.append(task.id)
                update.evidence.setdefault("paid_off_clues", []).append({
                    "task_id": task.id,
                    **evidence,
                })
            elif task.reinforce_chapters and chapter in task.reinforce_chapters:
                task.status = "reinforced"
                task.updated_at = _now()
                update.reinforced_clues.append(task.id)

        for question in canon.reader_questions.values():
            if question.status in {"open", "focused"}:
                evidence = self.matcher.match_text_evidence(
                    text,
                    self.matcher.candidate_fragments(question.question),
                    min_overlap=0.68,
                )
                if question.is_due(chapter) and evidence:
                    question.status = "focused"
                    question.updated_at = _now()
                    update.evidence.setdefault("focused_reader_questions", []).append({
                        "question_id": question.id,
                        **evidence,
                    })
                if question.canon_id in update.revealed_nodes:
                    question.status = "answered"
                    question.answered_chapter = chapter
                    question.answer_summary = question.answer_summary or "随本章揭示更新"
                    question.updated_at = _now()
                    update.resolved_reader_questions.append(question.id)
                    update.evidence.setdefault("resolved_reader_questions", []).append({
                        "question_id": question.id,
                        "canon_id": question.canon_id,
                        "match_type": "canon_revealed",
                        "score": 1.0,
                    })

        validation = self.validate_chapter_text(chapter, text)
        update.leak_issues = list(validation.get("issues", []) or [])
        update.canon_score = int(validation.get("score", 100) or 100)
        data = update.to_dict()
        data["disclosed_nodes"] = data["revealed_nodes"]
        data["paid_off_setups"] = data["paid_off_clues"]
        return data

    def validate_chapter_text(self, chapter: int, text: str) -> Dict[str, Any]:
        """Validate chapter text against hidden-canon disclosure rules."""
        canon = self.canon
        issues: List[str] = []
        score = 100
        text = text or ""
        for node in canon.nodes.values():
            if node.forbidden_before_chapter and chapter < node.forbidden_before_chapter:
                evidence = self.matcher.match_text_evidence(
                    text,
                    self.matcher.candidate_fragments(node.actual_canon),
                    min_overlap=0.72,
                )
                if evidence:
                    issues.append(f"提前明说叙事事实: {node.title}")
                    score -= 35
        overdue_nodes = canon.overdue_nodes(chapter)
        overdue_tasks = canon.overdue_tasks(chapter)
        if overdue_nodes:
            issues.append(f"存在{len(overdue_nodes)}个超期叙事事实未公开")
            score -= min(20, len(overdue_nodes) * 3)
        if overdue_tasks:
            issues.append(f"存在{len(overdue_tasks)}个超期铺设未兑现")
            score -= min(20, len(overdue_tasks) * 2)
        return {"passed": score >= 70, "score": max(score, 0), "issues": issues}


class CanonPlanExecutionEvaluator:
    """Compare planned Canon work with post-writing Canon updates."""

    def evaluate(
        self,
        canon_plan: Mapping[str, Any],
        canon_update: Mapping[str, Any],
    ) -> Dict[str, Any]:
        plan = dict(canon_plan or {})
        update = dict(canon_update or {})
        planned_reveals = list(plan.get("allowed_reveals") or [])
        planned_clues = list(plan.get("reinforce_clues") or [])
        planned_questions = list(plan.get("reader_question_focus") or [])
        planned_forbidden = list(plan.get("forbidden_truths") or [])

        revealed_ids = set(update.get("revealed_nodes") or update.get("disclosed_nodes") or [])
        paid_clue_ids = set(update.get("paid_off_clues") or update.get("paid_off_setups") or [])
        reinforced_clue_ids = set(update.get("reinforced_clues") or [])
        resolved_question_ids = set(update.get("resolved_reader_questions") or [])
        evidence = update.get("evidence") or {}
        focused_question_ids = {
            item.get("question_id")
            for item in evidence.get("focused_reader_questions", [])
            if item.get("question_id")
        }

        completed_reveals = [
            item for item in planned_reveals
            if item.get("canon_id") in revealed_ids
        ]
        missing_reveals = [
            item for item in planned_reveals
            if item.get("canon_id") not in revealed_ids
        ]
        completed_clues = [
            item for item in planned_clues
            if item.get("task_id") in paid_clue_ids or item.get("task_id") in reinforced_clue_ids
        ]
        missing_clues = [
            item for item in planned_clues
            if item.get("task_id") not in paid_clue_ids and item.get("task_id") not in reinforced_clue_ids
        ]
        addressed_questions = [
            item for item in planned_questions
            if item.get("question_id") in resolved_question_ids or item.get("question_id") in focused_question_ids
        ]
        unresolved_questions = [
            item for item in planned_questions
            if item.get("question_id") not in resolved_question_ids and item.get("question_id") not in focused_question_ids
        ]
        leak_issues = list(update.get("leak_issues") or [])

        planned_total = len(planned_reveals) + len(planned_clues) + len(planned_questions)
        completed_total = len(completed_reveals) + len(completed_clues) + len(addressed_questions)
        missing_total = len(missing_reveals) + len(missing_clues) + len(unresolved_questions)
        completion_rate = completed_total / planned_total if planned_total else 1.0
        score = int(round(completion_rate * 100))
        score -= min(40, len(leak_issues) * 25)
        score -= min(20, len(missing_reveals) * 10)
        score = max(0, min(100, score))

        advice = []
        if missing_reveals:
            advice.append("下章优先补足未执行的揭示节点")
        if missing_clues:
            advice.append("下章补强或兑现遗漏的线索任务")
        if unresolved_questions:
            advice.append("继续推进读者问题，不要长期悬空")
        if leak_issues:
            advice.append("存在提前泄密风险，需回修正文或延后隐藏真相")
        if not advice:
            advice.append("CanonPlan 执行良好")

        return {
            "planned_counts": {
                "reveals": len(planned_reveals),
                "clues": len(planned_clues),
                "reader_questions": len(planned_questions),
                "forbidden_truths": len(planned_forbidden),
                "total": planned_total,
            },
            "completed_counts": {
                "reveals": len(completed_reveals),
                "clues": len(completed_clues),
                "reader_questions": len(addressed_questions),
                "total": completed_total,
            },
            "missing_counts": {
                "reveals": len(missing_reveals),
                "clues": len(missing_clues),
                "reader_questions": len(unresolved_questions),
                "total": missing_total,
            },
            "completed_reveals": completed_reveals,
            "missing_reveals": missing_reveals,
            "completed_clues": completed_clues,
            "missing_clues": missing_clues,
            "addressed_reader_questions": addressed_questions,
            "unresolved_reader_questions": unresolved_questions,
            "forbidden_violations": leak_issues,
            "completion_rate": round(completion_rate, 3),
            "score": score,
            "passed": score >= 70 and not leak_issues,
            "advice": advice,
        }
