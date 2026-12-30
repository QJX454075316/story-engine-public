"""Query and debt helpers for Canon OS state."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List


class CanonQuery:
    """Read-only Canon OS state queries used by planning and validation."""

    def __init__(self, canon: Any) -> None:
        self.canon = canon

    def due_nodes(self, chapter: int) -> List[Any]:
        return sorted(
            [node for node in self.canon.nodes.values() if node.is_due(chapter)],
            key=lambda n: (-n.importance, n.disclosure_window_end or 9999),
        )

    def overdue_nodes(self, chapter: int) -> List[Any]:
        return sorted(
            [node for node in self.canon.nodes.values() if node.is_overdue(chapter)],
            key=lambda n: (-n.importance, n.disclosure_window_end or 9999),
        )

    def due_tasks(self, chapter: int) -> List[Any]:
        return sorted(
            [task for task in self.canon.setup_tasks.values() if task.is_due(chapter)],
            key=lambda t: (t.payoff_window_end or 9999, t.plant_chapter),
        )

    def overdue_tasks(self, chapter: int) -> List[Any]:
        return sorted(
            [task for task in self.canon.setup_tasks.values() if task.is_overdue(chapter)],
            key=lambda t: (t.payoff_window_end or 9999, t.plant_chapter),
        )

    def visible_knowledge(self, pov_characters: Iterable[str]) -> List[Any]:
        holders = {"reader", *(str(c) for c in pov_characters if c)}
        return [
            item for item in self.canon.knowledge
            if item.holder_type == "reader" or item.holder_id in holders
        ]

    def disclosure_debt(self, chapter: int) -> Dict[str, Any]:
        overdue_nodes = self.overdue_nodes(chapter)
        overdue_tasks = self.overdue_tasks(chapter)
        overdue_questions = [
            q for q in self.canon.reader_questions.values()
            if q.is_overdue(chapter)
        ]
        active_nodes = [
            n for n in self.canon.nodes.values()
            if n.status not in {"disclosed", "canonized"}
        ]
        debt_score = (
            len(active_nodes)
            + len(overdue_nodes) * 3
            + len(overdue_tasks) * 2
            + len(overdue_questions) * 2
        )
        return {
            "active_nodes": len(active_nodes),
            "overdue_nodes": len(overdue_nodes),
            "overdue_setups": len(overdue_tasks),
            "overdue_reader_questions": len(overdue_questions),
            "debt_score": debt_score,
            "should_throttle_new_setups": debt_score > 25,
            "advice": "优先兑现超期铺设/揭示/读者问题" if overdue_nodes or overdue_tasks or overdue_questions else (
                "控制新增铺设" if debt_score > 25 else "可正常铺设与揭示"
            ),
        }
