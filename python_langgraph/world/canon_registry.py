"""State mutation helpers for Canon OS."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any


CANON_TYPES = {
    "world_rule",
    "hidden_world",
    "relationship",
    "character_fact",
    "power_rule",
    "history",
    "faction",
    "theme",
    "mystery",
    "secret",
    "plot_fact",
}

SETUP_TYPES = {
    "clue",
    "setup",
    "symbol",
    "promise",
    "misdirection",
    "relationship_setup",
    "rule_setup",
    "theme_setup",
}


def _now() -> str:
    return datetime.now().isoformat()


def _stable_id(prefix: str, *parts: Any) -> str:
    raw = "|".join(str(p or "") for p in parts)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"{prefix}_{digest}"


class CanonRegistry:
    """Register and update Canon OS state records."""

    def __init__(self, canon: Any) -> None:
        self.canon = canon

    def register_node(
        self,
        title: str,
        actual_canon: str,
        canon_type: str = "plot_fact",
        node_id: str = "",
        public_surface: str = "",
        chapter: int = 0,
        importance: int = 5,
        disclosure_window_start: int = 0,
        disclosure_window_end: int = 0,
        forbidden_before_chapter: int = 0,
    ) -> Any:
        from .canon_models import CanonNode

        canon = self.canon
        node_id = node_id or _stable_id("canon", title, actual_canon)
        node = canon.nodes.get(node_id)
        if node is None:
            node = CanonNode(
                id=node_id,
                title=title or actual_canon[:40] or node_id,
                canon_type=canon_type if canon_type in CANON_TYPES else "plot_fact",
                actual_canon=actual_canon,
                public_surface=public_surface,
                importance=importance,
                disclosure_window_start=disclosure_window_start,
                disclosure_window_end=disclosure_window_end,
                forbidden_before_chapter=forbidden_before_chapter,
            )
            canon.nodes[node_id] = node
        else:
            node.title = title or node.title
            node.actual_canon = actual_canon or node.actual_canon
            node.public_surface = public_surface or node.public_surface
            node.importance = max(node.importance, importance)
            node.updated_at = _now()
        if chapter > 0:
            self.update_knowledge(node.id, "reader", "reader", 0.0, "", 0.0, chapter, "unknown")
        return node

    def create_setup_task(
        self,
        canon_id: str,
        content: str,
        setup_type: str = "setup",
        plant_chapter: int = 0,
        payoff_window_start: int = 0,
        payoff_window_end: int = 0,
    ) -> Any:
        from .canon_models import SetupPayoffTask

        canon = self.canon
        task_id = _stable_id("setup", canon_id, setup_type, content)
        task = canon.setup_tasks.get(task_id)
        if task is None:
            task = SetupPayoffTask(
                id=task_id,
                canon_id=canon_id,
                setup_type=setup_type if setup_type in SETUP_TYPES else "setup",
                content=content,
                plant_chapter=plant_chapter,
                payoff_window_start=payoff_window_start,
                payoff_window_end=payoff_window_end,
            )
            canon.setup_tasks[task_id] = task
            node = canon.nodes.get(canon_id)
            if node and task_id not in node.setup_task_ids:
                node.setup_task_ids.append(task_id)
                node.updated_at = _now()
        return task

    def create_reveal_plan(
        self,
        canon_id: str,
        start_chapter: int = 0,
        end_chapter: int = 0,
        target_progress: float = 100.0,
        reveal_to: str = "reader",
        method: str = "surface",
    ) -> Any:
        from .canon_models import RevealPlan

        canon = self.canon
        plan_id = _stable_id("reveal", canon_id, start_chapter, end_chapter, reveal_to, method)
        plan = canon.reveal_plans.get(plan_id)
        if plan is None:
            plan = RevealPlan(
                id=plan_id,
                canon_id=canon_id,
                start_chapter=start_chapter,
                end_chapter=end_chapter,
                target_progress=target_progress,
                reveal_to=reveal_to,
                method=method,
            )
            canon.reveal_plans[plan_id] = plan
        else:
            plan.start_chapter = start_chapter or plan.start_chapter
            plan.end_chapter = end_chapter or plan.end_chapter
            plan.target_progress = max(plan.target_progress, target_progress)
            plan.reveal_to = reveal_to or plan.reveal_to
            plan.method = method or plan.method
            plan.updated_at = _now()
        node = canon.nodes.get(canon_id)
        if node:
            if start_chapter and not node.disclosure_window_start:
                node.disclosure_window_start = start_chapter
            if end_chapter and not node.disclosure_window_end:
                node.disclosure_window_end = end_chapter
            node.updated_at = _now()
        return plan

    def register_reader_question(
        self,
        question: str,
        opened_chapter: int,
        canon_id: str = "",
        expected_answer_start: int = 0,
        expected_answer_end: int = 0,
        urgency: int = 5,
    ) -> Any:
        from .canon_models import ReaderQuestion

        canon = self.canon
        question_id = _stable_id("rq", canon_id, question, opened_chapter)
        item = canon.reader_questions.get(question_id)
        if item is None:
            item = ReaderQuestion(
                id=question_id,
                question=question,
                canon_id=canon_id,
                opened_chapter=opened_chapter,
                expected_answer_start=expected_answer_start,
                expected_answer_end=expected_answer_end,
                urgency=urgency,
            )
            canon.reader_questions[question_id] = item
        else:
            item.expected_answer_start = expected_answer_start or item.expected_answer_start
            item.expected_answer_end = expected_answer_end or item.expected_answer_end
            item.urgency = max(item.urgency, urgency)
            item.updated_at = _now()
        return item

    def resolve_reader_question(self, question_id: str, chapter: int, summary: str = "") -> bool:
        item = self.canon.reader_questions.get(question_id)
        if not item:
            return False
        item.status = "answered"
        item.answered_chapter = chapter
        item.answer_summary = summary or item.answer_summary
        item.updated_at = _now()
        return True

    def update_knowledge(
        self,
        canon_id: str,
        holder_type: str,
        holder_id: str,
        known_progress: float,
        known_summary: str,
        certainty: float,
        chapter: int,
        belief_status: str = "partial",
    ) -> Any:
        from .canon_models import KnowledgeState

        canon = self.canon
        for item in canon.knowledge:
            if item.canon_id == canon_id and item.holder_type == holder_type and item.holder_id == holder_id:
                if known_progress >= item.known_progress:
                    item.known_progress = known_progress
                    item.known_summary = known_summary or item.known_summary
                    item.certainty = max(item.certainty, certainty)
                    item.last_updated_chapter = chapter
                    item.belief_status = belief_status or item.belief_status
                    item.updated_at = _now()
                return item
        item = KnowledgeState(
            canon_id=canon_id,
            holder_type=holder_type,
            holder_id=holder_id,
            known_progress=known_progress,
            known_summary=known_summary,
            certainty=certainty,
            last_updated_chapter=chapter,
            belief_status=belief_status,
        )
        canon.knowledge.append(item)
        return item
