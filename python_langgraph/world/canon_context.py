"""Planner and writer context rendering for Canon OS."""

from __future__ import annotations

from typing import Any, Iterable, Optional


class CanonContextBuilder:
    """Render Canon OS plans into planner-facing and writer-facing context."""

    def __init__(self, canon: Any) -> None:
        self.canon = canon

    def build_context(
        self,
        chapter: int,
        pov_characters: Optional[Iterable[str]] = None,
        max_items: int = 6,
    ) -> str:
        return self.build_writer_context(chapter, pov_characters=pov_characters, max_items=max_items)

    def build_planner_context(
        self,
        chapter: int,
        pov_characters: Optional[Iterable[str]] = None,
        max_items: int = 8,
    ) -> str:
        canon = self.canon
        plan = canon.build_plan(chapter, pov_characters=pov_characters, max_items=max_items)
        debt = canon.disclosure_debt(chapter)
        if not (
            plan.allowed_reveals
            or plan.reinforce_clues
            or plan.forbidden_truths
            or plan.reader_question_focus
            or debt["debt_score"]
        ):
            return ""
        lines = ["【Canon OS Planner：隐藏叙事主状态】"]
        lines.append(
            f"DisclosureDebt: active={debt['active_nodes']} "
            f"overdue_truth={debt['overdue_nodes']} overdue_setup={debt['overdue_setups']} "
            f"overdue_question={debt.get('overdue_reader_questions', 0)} "
            f"score={debt['debt_score']} advice={debt['advice']}"
        )
        if plan.allowed_reveals:
            lines.append("\n本章可揭示/应处理的真实节点（Planner 可见完整事实）:")
            for item in plan.allowed_reveals:
                node = canon.nodes.get(item["canon_id"])
                actual = (node.actual_canon if node else "")[:160]
                lines.append(f"- {item['title']}: actual={actual} | surface={item['surface']}")
        if plan.reinforce_clues:
            lines.append("\n本章可强化/兑现的线索任务:")
            for item in plan.reinforce_clues:
                lines.append(f"- [{item['setup_type']}] {item['content']}")
        if plan.reader_question_focus:
            lines.append("\n读者问题焦点:")
            for item in plan.reader_question_focus:
                lines.append(f"- {item['question']}")
        if plan.forbidden_truths:
            lines.append("\n禁止提前明说:")
            for item in plan.forbidden_truths:
                node = canon.nodes.get(item["canon_id"])
                actual = (node.actual_canon if node else "")[:120]
                lines.append(f"- {item['title']}: {actual}")
        return "\n".join(lines)

    def build_writer_context(
        self,
        chapter: int,
        pov_characters: Optional[Iterable[str]] = None,
        max_items: int = 6,
    ) -> str:
        canon = self.canon
        plan = canon.build_plan(chapter, pov_characters=pov_characters, max_items=max_items)
        # F2: 滚动已揭示清单（既往章节账本，预算内优先保留主线级）
        from .canon_revelations import revealed_facts

        revealed = revealed_facts(canon, before_chapter=chapter)
        if not (
            plan.allowed_reveals
            or plan.reinforce_clues
            or plan.forbidden_truths
            or plan.reader_question_focus
            or plan.character_knowledge_scope
            or revealed
        ):
            return ""
        lines = ["【Canon OS Writer：本章可写边界】"]
        if plan.allowed_reveals:
            lines.append("\n本章允许写出的表象/揭示:")
            for item in plan.allowed_reveals:
                lines.append(f"- {item['title']}: {item['surface']}")
        if plan.reinforce_clues:
            lines.append("\n本章可使用的线索/铺设:")
            for item in plan.reinforce_clues:
                lines.append(f"- [{item['setup_type']}] {item['content']}")
        if plan.reader_question_focus:
            lines.append("\n读者当前问题:")
            for item in plan.reader_question_focus:
                lines.append(f"- {item['question']}")
        if plan.character_knowledge_scope:
            lines.append("\n当前可写入正文的认知边界:")
            for item in plan.character_knowledge_scope:
                node = canon.nodes.get(item["canon_id"])
                title = node.title if node else item["canon_id"]
                lines.append(
                    f"- {item['holder_type']}:{item['holder_id']} 对「{title}」认知 "
                    f"{item['known_progress']:.0f}% / certainty {item['certainty']:.0f}%: "
                    f"{item['known_summary']}"
                )
        if plan.forbidden_truths:
            lines.append("\n禁止提前明说:")
            for item in plan.forbidden_truths:
                lines.append(f"- {item['title']}（只能写表象，不得解释真实原因）")
        if revealed:
            lines.append("\n已揭示信息清单:")
            for fact in revealed:
                known = f"（已知晓：{'、'.join(fact['known_by'])}）" if fact["known_by"] else ""
                lines.append(f"- [第{fact['chapter']}章] {fact['summary'][:80]}{known}")
            lines.append(
                "以上信息已揭示，只能作为已知信息推进，"
                "不得再次作为悬念或新发现书写。"
            )
        return "\n".join(lines)
