"""Canon OS - genre-neutral narrative fact and knowledge control.

This module generalizes truth/foreshadow/suspense/worldview control into
canon facts, holder knowledge, disclosure windows, and setup-payoff tasks.
It is intentionally deterministic so it can run in the CLI chapter pipeline
without adding extra LLM calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .canon_matcher import CanonTextMatcher
from .canon_models import (
    CanonNode,
    CanonPlan,
    CanonUpdate,
    KnowledgeState,
    ReaderQuestion,
    RevealPlan,
    SetupPayoffTask,
)


CANON_OS_SCHEMA_VERSION = "1.1"


class CanonOS:
    """Persistent Canon OS state for a work folder."""

    def __init__(
        self,
        nodes: Optional[Dict[str, CanonNode]] = None,
        knowledge: Optional[List[KnowledgeState]] = None,
        setup_tasks: Optional[Dict[str, SetupPayoffTask]] = None,
        reveal_plans: Optional[Dict[str, RevealPlan]] = None,
        reader_questions: Optional[Dict[str, ReaderQuestion]] = None,
    ):
        self.nodes: Dict[str, CanonNode] = nodes or {}
        self.knowledge: List[KnowledgeState] = knowledge or []
        self.setup_tasks: Dict[str, SetupPayoffTask] = setup_tasks or {}
        self.reveal_plans: Dict[str, RevealPlan] = reveal_plans or {}
        self.reader_questions: Dict[str, ReaderQuestion] = reader_questions or {}
        self.matcher = CanonTextMatcher()

    @classmethod
    def load(cls, work_path: str = "") -> "CanonOS":
        path = cls.state_path(work_path)
        if not path or not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanonOS":
        nodes = {
            nid: CanonNode.from_dict(item)
            for nid, item in (data.get("nodes") or {}).items()
            if isinstance(item, dict)
        }
        knowledge = [
            KnowledgeState.from_dict(item)
            for item in (data.get("knowledge") or [])
            if isinstance(item, dict)
        ]
        tasks = {
            tid: SetupPayoffTask.from_dict(item)
            for tid, item in (data.get("setup_tasks") or {}).items()
            if isinstance(item, dict)
        }
        reveal_plans = {
            rid: RevealPlan.from_dict(item)
            for rid, item in (data.get("reveal_plans") or {}).items()
            if isinstance(item, dict)
        }
        reader_questions = {
            qid: ReaderQuestion.from_dict(item)
            for qid, item in (data.get("reader_questions") or {}).items()
            if isinstance(item, dict)
        }
        return cls(
            nodes=nodes,
            knowledge=knowledge,
            setup_tasks=tasks,
            reveal_plans=reveal_plans,
            reader_questions=reader_questions,
        )

    @staticmethod
    def state_path(work_path: str = "") -> Optional[Path]:
        if not work_path:
            return None
        return Path(work_path).expanduser().resolve() / ".novel" / "canon_os.json"

    def save(self, work_path: str = "") -> bool:
        path = self.state_path(work_path)
        if not path:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": CANON_OS_SCHEMA_VERSION,
            "nodes": {nid: node.to_dict() for nid, node in self.nodes.items()},
            "knowledge": [item.to_dict() for item in self.knowledge],
            "setup_tasks": {tid: task.to_dict() for tid, task in self.setup_tasks.items()},
            "reveal_plans": {rid: plan.to_dict() for rid, plan in self.reveal_plans.items()},
            "reader_questions": {qid: q.to_dict() for qid, q in self.reader_questions.items()},
        }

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
    ) -> CanonNode:
        from .canon_registry import CanonRegistry

        return CanonRegistry(self).register_node(
            title=title,
            actual_canon=actual_canon,
            canon_type=canon_type,
            node_id=node_id,
            public_surface=public_surface,
            chapter=chapter,
            importance=importance,
            disclosure_window_start=disclosure_window_start,
            disclosure_window_end=disclosure_window_end,
            forbidden_before_chapter=forbidden_before_chapter,
        )

    def create_setup_task(
        self,
        canon_id: str,
        content: str,
        setup_type: str = "setup",
        plant_chapter: int = 0,
        payoff_window_start: int = 0,
        payoff_window_end: int = 0,
    ) -> SetupPayoffTask:
        from .canon_registry import CanonRegistry

        return CanonRegistry(self).create_setup_task(
            canon_id=canon_id,
            content=content,
            setup_type=setup_type,
            plant_chapter=plant_chapter,
            payoff_window_start=payoff_window_start,
            payoff_window_end=payoff_window_end,
        )

    def create_reveal_plan(
        self,
        canon_id: str,
        start_chapter: int = 0,
        end_chapter: int = 0,
        target_progress: float = 100.0,
        reveal_to: str = "reader",
        method: str = "surface",
    ) -> RevealPlan:
        from .canon_registry import CanonRegistry

        return CanonRegistry(self).create_reveal_plan(
            canon_id=canon_id,
            start_chapter=start_chapter,
            end_chapter=end_chapter,
            target_progress=target_progress,
            reveal_to=reveal_to,
            method=method,
        )

    def register_reader_question(
        self,
        question: str,
        opened_chapter: int,
        canon_id: str = "",
        expected_answer_start: int = 0,
        expected_answer_end: int = 0,
        urgency: int = 5,
    ) -> ReaderQuestion:
        from .canon_registry import CanonRegistry

        return CanonRegistry(self).register_reader_question(
            question=question,
            opened_chapter=opened_chapter,
            canon_id=canon_id,
            expected_answer_start=expected_answer_start,
            expected_answer_end=expected_answer_end,
            urgency=urgency,
        )

    def resolve_reader_question(self, question_id: str, chapter: int, summary: str = "") -> bool:
        from .canon_registry import CanonRegistry

        return CanonRegistry(self).resolve_reader_question(question_id, chapter, summary=summary)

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
    ) -> KnowledgeState:
        from .canon_registry import CanonRegistry

        return CanonRegistry(self).update_knowledge(
            canon_id=canon_id,
            holder_type=holder_type,
            holder_id=holder_id,
            known_progress=known_progress,
            known_summary=known_summary,
            certainty=certainty,
            chapter=chapter,
            belief_status=belief_status,
        )

    def ingest_outline_item(self, item: Dict[str, Any], chapter: int) -> None:
        from .canon_outline_ingestor import CanonOutlineIngestor

        return CanonOutlineIngestor(self).ingest_outline_item(item, chapter)

    def ingest_outline(self, outline: Any) -> int:
        from .canon_outline_ingestor import CanonOutlineIngestor

        return CanonOutlineIngestor(self).ingest_outline(outline)

    def due_nodes(self, chapter: int) -> List[CanonNode]:
        from .canon_query import CanonQuery

        return CanonQuery(self).due_nodes(chapter)

    def overdue_nodes(self, chapter: int) -> List[CanonNode]:
        from .canon_query import CanonQuery

        return CanonQuery(self).overdue_nodes(chapter)

    def due_tasks(self, chapter: int) -> List[SetupPayoffTask]:
        from .canon_query import CanonQuery

        return CanonQuery(self).due_tasks(chapter)

    def overdue_tasks(self, chapter: int) -> List[SetupPayoffTask]:
        from .canon_query import CanonQuery

        return CanonQuery(self).overdue_tasks(chapter)

    def disclosure_debt(self, chapter: int) -> Dict[str, Any]:
        from .canon_query import CanonQuery

        return CanonQuery(self).disclosure_debt(chapter)

    def health_report(self, chapter: int = 0, public_worldview: Any = None) -> Dict[str, Any]:
        from .canon_health import CanonHealthInspector

        return CanonHealthInspector(self, schema_version=CANON_OS_SCHEMA_VERSION).health_report(
            chapter,
            public_worldview=public_worldview,
        )

    def scan_public_worldview(self, public_worldview: Any, max_items: int = 20) -> List[Dict[str, Any]]:
        from .canon_health import CanonHealthInspector

        return CanonHealthInspector(self, schema_version=CANON_OS_SCHEMA_VERSION).scan_public_worldview(
            public_worldview,
            max_items=max_items,
        )

    def _flatten_public_text(self, value: Any) -> str:
        from .canon_health import CanonHealthInspector

        return CanonHealthInspector(self, schema_version=CANON_OS_SCHEMA_VERSION).flatten_public_text(value)

    def repair_mirrors(self) -> Dict[str, int]:
        from .canon_health import CanonHealthInspector

        return CanonHealthInspector(self, schema_version=CANON_OS_SCHEMA_VERSION).repair_mirrors()

    def build_plan(
        self,
        chapter: int,
        pov_characters: Optional[Iterable[str]] = None,
        max_items: int = 8,
    ) -> CanonPlan:
        from .canon_plan_builder import CanonPlanBuilder

        return CanonPlanBuilder(self).build_plan(
            chapter,
            pov_characters=pov_characters,
            max_items=max_items,
        )

    def build_context(
        self,
        chapter: int,
        pov_characters: Optional[Iterable[str]] = None,
        max_items: int = 6,
    ) -> str:
        from .canon_context import CanonContextBuilder

        return CanonContextBuilder(self).build_context(
            chapter,
            pov_characters=pov_characters,
            max_items=max_items,
        )

    def build_planner_context(
        self,
        chapter: int,
        pov_characters: Optional[Iterable[str]] = None,
        max_items: int = 8,
    ) -> str:
        from .canon_context import CanonContextBuilder

        return CanonContextBuilder(self).build_planner_context(
            chapter,
            pov_characters=pov_characters,
            max_items=max_items,
        )

    def build_writer_context(
        self,
        chapter: int,
        pov_characters: Optional[Iterable[str]] = None,
        max_items: int = 6,
    ) -> str:
        from .canon_context import CanonContextBuilder

        return CanonContextBuilder(self).build_writer_context(
            chapter,
            pov_characters=pov_characters,
            max_items=max_items,
        )

    def visible_knowledge(self, pov_characters: Iterable[str]) -> List[KnowledgeState]:
        from .canon_query import CanonQuery

        return CanonQuery(self).visible_knowledge(pov_characters)

    def _normalize_match_text(self, value: str) -> str:
        return self.matcher.normalize(value)

    def _candidate_fragments(self, *values: str) -> List[str]:
        return self.matcher.candidate_fragments(*values)

    def _match_text_evidence(
        self,
        text: str,
        candidates: Iterable[str],
        min_overlap: float = 0.62,
    ) -> Optional[Dict[str, Any]]:
        return self.matcher.match_text_evidence(text, candidates, min_overlap=min_overlap)

    def _best_overlap_snippet(self, text: str, normalized_probe: str) -> str:
        return self.matcher.best_overlap_snippet(text, normalized_probe)

    def _snippet_around(self, text: str, probe: str, radius: int = 48) -> str:
        return self.matcher.snippet_around(text, probe, radius=radius)

    def _character_near_evidence(
        self,
        text: str,
        character_name: str,
        evidence: Dict[str, Any],
        radius: int = 96,
    ) -> bool:
        return self.matcher.character_near_evidence(text, character_name, evidence, radius=radius)

    def mark_from_chapter_text(
        self,
        chapter: int,
        text: str,
        character_names: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        from .canon_chapter_updater import CanonChapterUpdater

        return CanonChapterUpdater(self).mark_from_chapter_text(
            chapter=chapter,
            text=text,
            character_names=character_names,
        )

    def evaluate_plan_execution(
        self,
        canon_plan: Dict[str, Any],
        canon_update: Dict[str, Any],
    ) -> Dict[str, Any]:
        from .canon_chapter_updater import CanonPlanExecutionEvaluator

        return CanonPlanExecutionEvaluator().evaluate(canon_plan or {}, canon_update or {})

    def validate_chapter_text(self, chapter: int, text: str) -> Dict[str, Any]:
        from .canon_chapter_updater import CanonChapterUpdater

        return CanonChapterUpdater(self).validate_chapter_text(chapter, text)
