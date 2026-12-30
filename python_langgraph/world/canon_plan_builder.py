"""Structured CanonPlan construction for Canon OS."""

from __future__ import annotations

from typing import Any, Iterable, Optional


class CanonPlanBuilder:
    """Build structured chapter-level Canon plans from Canon OS state."""

    def __init__(self, canon: Any) -> None:
        self.canon = canon

    def build_plan(
        self,
        chapter: int,
        pov_characters: Optional[Iterable[str]] = None,
        max_items: int = 8,
    ) -> Any:
        from .canon_models import CanonPlan

        canon = self.canon
        due_nodes = (canon.overdue_nodes(chapter) + canon.due_nodes(chapter))[:max_items]
        due_tasks = (canon.overdue_tasks(chapter) + canon.due_tasks(chapter))[:max_items]
        forbidden_nodes = [
            node for node in canon.nodes.values()
            if node.forbidden_before_chapter and chapter < node.forbidden_before_chapter
        ][:max_items]
        due_questions = sorted(
            [
                q for q in canon.reader_questions.values()
                if q.is_overdue(chapter) or q.is_due(chapter) or q.status == "focused"
            ],
            key=lambda q: (-q.urgency, q.expected_answer_end or 9999),
        )[:max_items]
        visible = canon.visible_knowledge(pov_characters or [])[:max_items]
        allowed_reveals = [
            {
                "canon_id": node.id,
                "title": node.title,
                "canon_type": node.canon_type,
                "surface": node.public_surface or node.title,
                "current_progress": node.disclosure_progress,
                "target_progress": 100.0,
                "overdue": node.is_overdue(chapter),
            }
            for node in due_nodes
        ]
        reinforce_clues = [
            {
                "task_id": task.id,
                "canon_id": task.canon_id,
                "setup_type": task.setup_type,
                "content": task.content,
                "status": task.status,
                "overdue": task.is_overdue(chapter),
            }
            for task in due_tasks
        ]
        forbidden_truths = [
            {
                "canon_id": node.id,
                "title": node.title,
                "forbidden_before_chapter": node.forbidden_before_chapter,
                "surface": node.public_surface or node.title,
            }
            for node in forbidden_nodes
        ]
        reader_focus = [
            {
                "question_id": q.id,
                "question": q.question,
                "canon_id": q.canon_id,
                "urgency": q.urgency,
                "status": q.status,
                "overdue": q.is_overdue(chapter),
            }
            for q in due_questions
        ]
        character_scope = [
            {
                "canon_id": item.canon_id,
                "holder_type": item.holder_type,
                "holder_id": item.holder_id,
                "known_progress": item.known_progress,
                "known_summary": item.known_summary,
                "certainty": item.certainty,
                "belief_status": item.belief_status,
            }
            for item in visible
        ]
        reader_delta = [
            {
                "canon_id": item["canon_id"],
                "title": item["title"],
                "expected_progress": item["target_progress"],
                "surface": item["surface"],
            }
            for item in allowed_reveals
        ]
        return CanonPlan(
            chapter=chapter,
            allowed_reveals=allowed_reveals,
            reinforce_clues=reinforce_clues,
            forbidden_truths=forbidden_truths,
            reader_question_focus=reader_focus,
            character_knowledge_scope=character_scope,
            reader_knowledge_delta_expected=reader_delta,
            debt=canon.disclosure_debt(chapter),
        )
