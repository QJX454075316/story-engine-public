"""Deterministic conflict floor for goal facts."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence


def detect_conflicts(
    goal: Any,
    candidates: Sequence[str],
    confidence: float,
    source_votes: Optional[Sequence[Dict[str, Any]]] = None,
) -> List[str]:
    """Return stable conflict reasons without invoking an LLM."""
    del candidates, confidence
    operations = set(getattr(goal, "operations", []) or [])
    constraints = set(getattr(goal, "constraints", []) or [])
    forbidden = set(getattr(goal, "forbidden_actions", []) or [])
    assets = set(getattr(goal, "target_assets", []) or [])
    reasons = list(getattr(goal, "conflicts", []) or [])

    votes = [
        vote for vote in (source_votes or [])
        if vote.get("intent") not in {None, "", "chat", "goal_facts"}
    ]
    intents = {str(vote.get("intent")) for vote in votes}
    scores = [float(vote.get("confidence") or 0.0) for vote in votes]
    if (
        getattr(goal, "risk_level", "low") == "high"
        and len(intents) > 1
        and len(scores) > 1
        and max(scores) - min(scores) <= 0.1
    ):
        reasons.append("高风险请求的意图来源判断接近且不一致")
    if "regenerate" in operations and "overwrite_existing_assets" in forbidden:
        reasons.append("重写/重新生成操作与不要覆盖约束冲突")
    if "delete" in operations and "no_modify_assets" in forbidden:
        reasons.append("删除操作与禁止修改约束冲突")
    if "write" in operations and "readonly_analysis" in constraints:
        reasons.append("写入操作与只读分析约束冲突")
    if (
        assets == {"public_worldview"}
        and operations.intersection({"write", "append", "update", "regenerate", "delete"})
        and "modify_public_worldview" in forbidden
    ):
        reasons.append("公开世界观写入操作超出允许的资产范围")

    return _dedupe(reasons)


def _dedupe(items: Sequence[str]) -> List[str]:
    seen = set()
    result: List[str] = []
    for item in items:
        value = str(item or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result
