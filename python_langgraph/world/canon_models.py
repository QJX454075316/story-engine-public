"""Data models for Canon OS.

These dataclasses are intentionally free of persistence and orchestration
logic.  CanonOS owns state loading/saving, while registry/planner/updater
modules operate on these records.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List


def _now() -> str:
    return datetime.now().isoformat()


@dataclass
class CanonNode:
    """A genre-neutral narrative fact."""

    id: str
    title: str
    canon_type: str = "plot_fact"
    actual_canon: str = ""
    public_surface: str = ""
    status: str = "hidden"  # hidden, partial, disclosed, canonized
    importance: int = 5
    parent_ids: List[str] = field(default_factory=list)
    child_ids: List[str] = field(default_factory=list)
    setup_task_ids: List[str] = field(default_factory=list)
    disclosure_progress: float = 0.0
    reader_knowledge: float = 0.0
    disclosure_window_start: int = 0
    disclosure_window_end: int = 0
    forbidden_before_chapter: int = 0
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def is_due(self, chapter: int) -> bool:
        return (
            self.status not in {"disclosed", "canonized"}
            and self.disclosure_window_start > 0
            and self.disclosure_window_start <= chapter <= (self.disclosure_window_end or 9999)
        )

    def is_overdue(self, chapter: int) -> bool:
        return (
            self.status not in {"disclosed", "canonized"}
            and self.disclosure_window_end > 0
            and chapter > self.disclosure_window_end
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "canon_type": self.canon_type,
            "actual_canon": self.actual_canon,
            "public_surface": self.public_surface,
            "status": self.status,
            "importance": self.importance,
            "parent_ids": self.parent_ids,
            "child_ids": self.child_ids,
            "setup_task_ids": self.setup_task_ids,
            "disclosure_progress": self.disclosure_progress,
            "reader_knowledge": self.reader_knowledge,
            "disclosure_window_start": self.disclosure_window_start,
            "disclosure_window_end": self.disclosure_window_end,
            "forbidden_before_chapter": self.forbidden_before_chapter,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanonNode":
        return cls(
            id=str(data.get("id", "")),
            title=str(data.get("title", "")),
            canon_type=str(data.get("canon_type", "plot_fact")),
            actual_canon=str(data.get("actual_canon", "")),
            public_surface=str(data.get("public_surface", "")),
            status=str(data.get("status", "hidden")),
            importance=int(data.get("importance", 5) or 5),
            parent_ids=list(data.get("parent_ids", []) or []),
            child_ids=list(data.get("child_ids", []) or []),
            setup_task_ids=list(data.get("setup_task_ids", []) or []),
            disclosure_progress=float(data.get("disclosure_progress", 0.0) or 0.0),
            reader_knowledge=float(data.get("reader_knowledge", 0.0) or 0.0),
            disclosure_window_start=int(data.get("disclosure_window_start", 0) or 0),
            disclosure_window_end=int(data.get("disclosure_window_end", 0) or 0),
            forbidden_before_chapter=int(data.get("forbidden_before_chapter", 0) or 0),
            created_at=str(data.get("created_at", "") or _now()),
            updated_at=str(data.get("updated_at", "") or _now()),
        )


@dataclass
class KnowledgeState:
    """What a holder currently knows or believes about a CanonNode."""

    canon_id: str
    holder_type: str = "reader"  # reader, character, narrator
    holder_id: str = "reader"
    known_progress: float = 0.0
    known_summary: str = ""
    certainty: float = 0.0
    last_updated_chapter: int = 0
    belief_status: str = "unknown"  # unknown, mistaken, partial, accurate
    updated_at: str = field(default_factory=_now)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "canon_id": self.canon_id,
            "holder_type": self.holder_type,
            "holder_id": self.holder_id,
            "known_progress": self.known_progress,
            "known_summary": self.known_summary,
            "certainty": self.certainty,
            "last_updated_chapter": self.last_updated_chapter,
            "belief_status": self.belief_status,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "KnowledgeState":
        return cls(
            canon_id=str(data.get("canon_id", "")),
            holder_type=str(data.get("holder_type", "reader")),
            holder_id=str(data.get("holder_id", "reader")),
            known_progress=float(data.get("known_progress", 0.0) or 0.0),
            known_summary=str(data.get("known_summary", "")),
            certainty=float(data.get("certainty", 0.0) or 0.0),
            last_updated_chapter=int(data.get("last_updated_chapter", 0) or 0),
            belief_status=str(data.get("belief_status", "unknown")),
            updated_at=str(data.get("updated_at", "") or _now()),
        )


@dataclass
class SetupPayoffTask:
    """A setup/payoff task derived from a CanonNode."""

    id: str
    canon_id: str
    setup_type: str = "setup"
    content: str = ""
    plant_chapter: int = 0
    reinforce_chapters: List[int] = field(default_factory=list)
    payoff_window_start: int = 0
    payoff_window_end: int = 0
    status: str = "planned"  # planned, planted, reinforced, due, paid_off, abandoned
    payoff_chapter: int = 0
    payoff_content: str = ""
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def is_due(self, chapter: int) -> bool:
        return (
            self.status not in {"paid_off", "abandoned"}
            and self.payoff_window_start > 0
            and self.payoff_window_start <= chapter <= (self.payoff_window_end or 9999)
        )

    def is_overdue(self, chapter: int) -> bool:
        return (
            self.status not in {"paid_off", "abandoned"}
            and self.payoff_window_end > 0
            and chapter > self.payoff_window_end
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "canon_id": self.canon_id,
            "setup_type": self.setup_type,
            "content": self.content,
            "plant_chapter": self.plant_chapter,
            "reinforce_chapters": self.reinforce_chapters,
            "payoff_window_start": self.payoff_window_start,
            "payoff_window_end": self.payoff_window_end,
            "status": self.status,
            "payoff_chapter": self.payoff_chapter,
            "payoff_content": self.payoff_content,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SetupPayoffTask":
        return cls(
            id=str(data.get("id", "")),
            canon_id=str(data.get("canon_id", "")),
            setup_type=str(data.get("setup_type", "setup")),
            content=str(data.get("content", "")),
            plant_chapter=int(data.get("plant_chapter", 0) or 0),
            reinforce_chapters=list(data.get("reinforce_chapters", []) or []),
            payoff_window_start=int(data.get("payoff_window_start", 0) or 0),
            payoff_window_end=int(data.get("payoff_window_end", 0) or 0),
            status=str(data.get("status", "planned")),
            payoff_chapter=int(data.get("payoff_chapter", 0) or 0),
            payoff_content=str(data.get("payoff_content", "")),
            created_at=str(data.get("created_at", "") or _now()),
            updated_at=str(data.get("updated_at", "") or _now()),
        )


@dataclass
class RevealPlan:
    """A first-class disclosure plan for a CanonNode."""

    id: str
    canon_id: str
    start_chapter: int = 0
    end_chapter: int = 0
    target_progress: float = 0.0
    reveal_to: str = "reader"  # reader, character, narrator
    method: str = "surface"
    status: str = "planned"  # planned, active, completed, blocked
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def is_due(self, chapter: int) -> bool:
        return (
            self.status != "completed"
            and self.start_chapter > 0
            and self.start_chapter <= chapter <= (self.end_chapter or 9999)
        )

    def is_overdue(self, chapter: int) -> bool:
        return (
            self.status != "completed"
            and self.end_chapter > 0
            and chapter > self.end_chapter
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "canon_id": self.canon_id,
            "start_chapter": self.start_chapter,
            "end_chapter": self.end_chapter,
            "target_progress": self.target_progress,
            "reveal_to": self.reveal_to,
            "method": self.method,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RevealPlan":
        return cls(
            id=str(data.get("id", "")),
            canon_id=str(data.get("canon_id", "")),
            start_chapter=int(data.get("start_chapter", 0) or 0),
            end_chapter=int(data.get("end_chapter", 0) or 0),
            target_progress=float(data.get("target_progress", 0.0) or 0.0),
            reveal_to=str(data.get("reveal_to", "reader")),
            method=str(data.get("method", "surface")),
            status=str(data.get("status", "planned")),
            created_at=str(data.get("created_at", "") or _now()),
            updated_at=str(data.get("updated_at", "") or _now()),
        )


@dataclass
class ReaderQuestion:
    """A reader-facing question linked to Canon OS."""

    id: str
    question: str
    canon_id: str = ""
    opened_chapter: int = 0
    expected_answer_start: int = 0
    expected_answer_end: int = 0
    urgency: int = 5
    status: str = "open"  # open, focused, answered, abandoned
    answer_summary: str = ""
    answered_chapter: int = 0
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def is_due(self, chapter: int) -> bool:
        return (
            self.status in {"open", "focused"}
            and self.expected_answer_start > 0
            and self.expected_answer_start <= chapter <= (self.expected_answer_end or 9999)
        )

    def is_overdue(self, chapter: int) -> bool:
        return (
            self.status in {"open", "focused"}
            and self.expected_answer_end > 0
            and chapter > self.expected_answer_end
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "canon_id": self.canon_id,
            "opened_chapter": self.opened_chapter,
            "expected_answer_start": self.expected_answer_start,
            "expected_answer_end": self.expected_answer_end,
            "urgency": self.urgency,
            "status": self.status,
            "answer_summary": self.answer_summary,
            "answered_chapter": self.answered_chapter,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ReaderQuestion":
        return cls(
            id=str(data.get("id", "")),
            question=str(data.get("question", "")),
            canon_id=str(data.get("canon_id", "")),
            opened_chapter=int(data.get("opened_chapter", 0) or 0),
            expected_answer_start=int(data.get("expected_answer_start", 0) or 0),
            expected_answer_end=int(data.get("expected_answer_end", 0) or 0),
            urgency=int(data.get("urgency", 5) or 5),
            status=str(data.get("status", "open")),
            answer_summary=str(data.get("answer_summary", "")),
            answered_chapter=int(data.get("answered_chapter", 0) or 0),
            created_at=str(data.get("created_at", "") or _now()),
            updated_at=str(data.get("updated_at", "") or _now()),
        )


@dataclass
class CanonPlan:
    """Structured Canon OS plan for one chapter."""

    chapter: int
    allowed_reveals: List[Dict[str, Any]] = field(default_factory=list)
    reinforce_clues: List[Dict[str, Any]] = field(default_factory=list)
    forbidden_truths: List[Dict[str, Any]] = field(default_factory=list)
    reader_question_focus: List[Dict[str, Any]] = field(default_factory=list)
    character_knowledge_scope: List[Dict[str, Any]] = field(default_factory=list)
    reader_knowledge_delta_expected: List[Dict[str, Any]] = field(default_factory=list)
    debt: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chapter": self.chapter,
            "allowed_reveals": self.allowed_reveals,
            "reinforce_clues": self.reinforce_clues,
            "forbidden_truths": self.forbidden_truths,
            "reader_question_focus": self.reader_question_focus,
            "character_knowledge_scope": self.character_knowledge_scope,
            "reader_knowledge_delta_expected": self.reader_knowledge_delta_expected,
            "debt": self.debt,
        }


@dataclass
class CanonUpdate:
    """Structured Canon OS update extracted after chapter writing."""

    chapter: int
    revealed_nodes: List[str] = field(default_factory=list)
    reinforced_clues: List[str] = field(default_factory=list)
    paid_off_clues: List[str] = field(default_factory=list)
    opened_reader_questions: List[str] = field(default_factory=list)
    resolved_reader_questions: List[str] = field(default_factory=list)
    reader_knowledge_delta: List[Dict[str, Any]] = field(default_factory=list)
    character_knowledge_delta: List[Dict[str, Any]] = field(default_factory=list)
    leak_issues: List[str] = field(default_factory=list)
    evidence: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    canon_score: int = 100

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chapter": self.chapter,
            "revealed_nodes": self.revealed_nodes,
            "reinforced_clues": self.reinforced_clues,
            "paid_off_clues": self.paid_off_clues,
            "opened_reader_questions": self.opened_reader_questions,
            "resolved_reader_questions": self.resolved_reader_questions,
            "reader_knowledge_delta": self.reader_knowledge_delta,
            "character_knowledge_delta": self.character_knowledge_delta,
            "leak_issues": self.leak_issues,
            "evidence": self.evidence,
            "canon_score": self.canon_score,
        }
