"""Health checks and repair utilities for Canon OS state."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from .canon_matcher import CanonTextMatcher


def _now() -> str:
    return datetime.now().isoformat()


class CanonHealthInspector:
    """Inspect and repair Canon OS derived state.

    The inspector is intentionally state-light: it operates on a CanonOS-like
    object and leaves the persistence boundary to CanonOS.
    """

    def __init__(self, canon: Any, schema_version: str = "1.0") -> None:
        self.canon = canon
        self.schema_version = schema_version
        self.matcher = getattr(canon, "matcher", None) or CanonTextMatcher()

    def health_report(self, chapter: int = 0, public_worldview: Any = None) -> Dict[str, Any]:
        """Return a deterministic single-source health report for Canon OS."""
        canon = self.canon
        ch = int(chapter or 10**9)
        issues: List[Dict[str, Any]] = []
        orphan_tasks = [
            task for task in canon.setup_tasks.values()
            if task.canon_id and task.canon_id not in canon.nodes
        ]
        orphan_reveals = [
            plan for plan in canon.reveal_plans.values()
            if plan.canon_id and plan.canon_id not in canon.nodes
        ]
        orphan_questions = [
            question for question in canon.reader_questions.values()
            if question.canon_id and question.canon_id not in canon.nodes
        ]
        if orphan_tasks:
            issues.append({
                "level": "warning",
                "code": "orphan_setup_tasks",
                "message": f"{len(orphan_tasks)} 个铺设任务指向不存在的 Canon 节点",
                "ids": [task.id for task in orphan_tasks[:10]],
            })
        if orphan_reveals:
            issues.append({
                "level": "warning",
                "code": "orphan_reveal_plans",
                "message": f"{len(orphan_reveals)} 个揭示计划指向不存在的 Canon 节点",
                "ids": [plan.id for plan in orphan_reveals[:10]],
            })
        if orphan_questions:
            issues.append({
                "level": "warning",
                "code": "orphan_reader_questions",
                "message": f"{len(orphan_questions)} 个读者问题指向不存在的 Canon 节点",
                "ids": [question.id for question in orphan_questions[:10]],
            })

        overdue_nodes = canon.overdue_nodes(ch)
        overdue_tasks = canon.overdue_tasks(ch)
        overdue_questions = [q for q in canon.reader_questions.values() if q.is_overdue(ch)]
        if overdue_nodes:
            issues.append({
                "level": "warning",
                "code": "overdue_canon_nodes",
                "message": f"{len(overdue_nodes)} 个 Canon 节点已超过揭示窗口",
                "ids": [node.id for node in overdue_nodes[:10]],
            })
        if overdue_tasks:
            issues.append({
                "level": "warning",
                "code": "overdue_setup_tasks",
                "message": f"{len(overdue_tasks)} 个铺设任务已超过兑现窗口",
                "ids": [task.id for task in overdue_tasks[:10]],
            })
        if overdue_questions:
            issues.append({
                "level": "warning",
                "code": "overdue_reader_questions",
                "message": f"{len(overdue_questions)} 个读者问题已超过回答窗口",
                "ids": [question.id for question in overdue_questions[:10]],
            })

        planned_node_ids = {plan.canon_id for plan in canon.reveal_plans.values() if plan.canon_id}
        nodes_missing_reveal_plan = [
            node for node in canon.nodes.values()
            if node.status not in {"disclosed", "canonized"}
            and (node.disclosure_window_start or node.disclosure_window_end)
            and node.id not in planned_node_ids
        ]
        if nodes_missing_reveal_plan:
            issues.append({
                "level": "info",
                "code": "missing_reveal_plan",
                "message": f"{len(nodes_missing_reveal_plan)} 个节点有揭示窗口但没有 RevealPlan",
                "ids": [node.id for node in nodes_missing_reveal_plan[:10]],
            })

        hidden_without_surface = [
            node for node in canon.nodes.values()
            if node.canon_type in {"hidden_world", "secret", "mystery"}
            and node.actual_canon
            and not node.public_surface
        ]
        if hidden_without_surface:
            issues.append({
                "level": "warning",
                "code": "hidden_missing_public_surface",
                "message": f"{len(hidden_without_surface)} 个隐藏节点缺少公开表象，Writer 上下文可能过薄",
                "ids": [node.id for node in hidden_without_surface[:10]],
            })

        worldview_leaks = self.scan_public_worldview(public_worldview)
        if worldview_leaks:
            issues.append({
                "level": "warning",
                "code": "public_worldview_hidden_truth_leak",
                "message": f"公开世界观疑似混入 {len(worldview_leaks)} 个隐藏真相片段",
                "items": worldview_leaks[:10],
            })

        linked_task_ids = {
            task_id
            for node in canon.nodes.values()
            for task_id in (node.setup_task_ids or [])
        }
        unlinked_tasks = [
            task for task in canon.setup_tasks.values()
            if task.id not in linked_task_ids and task.canon_id in canon.nodes
        ]
        if unlinked_tasks:
            issues.append({
                "level": "info",
                "code": "unlinked_setup_mirror",
                "message": f"{len(unlinked_tasks)} 个铺设任务未回写到节点 setup_task_ids 镜像",
                "ids": [task.id for task in unlinked_tasks[:10]],
            })

        statuses: Dict[str, int] = {}
        for node in canon.nodes.values():
            statuses[node.status] = statuses.get(node.status, 0) + 1
        task_statuses: Dict[str, int] = {}
        for task in canon.setup_tasks.values():
            task_statuses[task.status] = task_statuses.get(task.status, 0) + 1
        question_statuses: Dict[str, int] = {}
        for question in canon.reader_questions.values():
            question_statuses[question.status] = question_statuses.get(question.status, 0) + 1

        return {
            "schema_version": self.schema_version,
            "chapter": ch,
            "summary": {
                "nodes": len(canon.nodes),
                "setup_tasks": len(canon.setup_tasks),
                "reveal_plans": len(canon.reveal_plans),
                "reader_questions": len(canon.reader_questions),
                "knowledge": len(canon.knowledge),
                "node_statuses": statuses,
                "setup_statuses": task_statuses,
                "reader_question_statuses": question_statuses,
            },
            "debt": canon.disclosure_debt(ch),
            "issues": issues,
            "passed": not any(issue.get("level") == "error" for issue in issues),
        }

    def scan_public_worldview(self, public_worldview: Any, max_items: int = 20) -> List[Dict[str, Any]]:
        """Detect hidden canon accidentally copied into public worldview text."""
        text = self.flatten_public_text(public_worldview)
        if not text.strip():
            return []
        leaks: List[Dict[str, Any]] = []
        for node in self.canon.nodes.values():
            if node.canon_type not in {"hidden_world", "secret", "mystery"}:
                continue
            if node.status in {"disclosed", "canonized"}:
                continue
            candidates = self.matcher.candidate_fragments(node.actual_canon)
            evidence = self.matcher.match_text_evidence(text, candidates, min_overlap=0.88)
            if not evidence:
                continue
            if evidence.get("match_type") != "substring" and float(evidence.get("score", 0.0)) < 0.92:
                continue
            leaks.append({
                "canon_id": node.id,
                "title": node.title,
                "canon_type": node.canon_type,
                "evidence": evidence,
            })
            if len(leaks) >= max_items:
                break
        return leaks

    def flatten_public_text(self, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            parts: List[str] = []
            for key, item in value.items():
                parts.append(str(key))
                parts.append(self.flatten_public_text(item))
            return "\n".join(part for part in parts if part)
        if isinstance(value, (list, tuple, set)):
            return "\n".join(self.flatten_public_text(item) for item in value)
        return str(value)

    def repair_mirrors(self) -> Dict[str, int]:
        """Repair derived mirror fields without changing canon facts."""
        canon = self.canon
        linked = 0
        for task in canon.setup_tasks.values():
            node = canon.nodes.get(task.canon_id)
            if node and task.id not in node.setup_task_ids:
                node.setup_task_ids.append(task.id)
                node.updated_at = _now()
                linked += 1
        existing_reveal_node_ids = {plan.canon_id for plan in canon.reveal_plans.values() if plan.canon_id}
        reveal_plans_created = 0
        for node in canon.nodes.values():
            if (
                node.id not in existing_reveal_node_ids
                and (node.disclosure_window_start or node.disclosure_window_end)
            ):
                canon.create_reveal_plan(
                    node.id,
                    start_chapter=node.disclosure_window_start,
                    end_chapter=node.disclosure_window_end,
                    target_progress=max(node.disclosure_progress, 100.0),
                )
                existing_reveal_node_ids.add(node.id)
                reveal_plans_created += 1
        return {"linked_setup_tasks": linked, "reveal_plans_created": reveal_plans_created}
