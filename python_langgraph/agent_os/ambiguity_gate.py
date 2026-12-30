"""Risk and ambiguity gate before executing a goal."""

from __future__ import annotations

from .models import GateDecision, GoalRequest
from .state_snapshot import ProjectStateSnapshot


class AmbiguityGate:
    """Decide whether a goal can execute directly or needs confirmation."""

    def decide(self, request: GoalRequest, state: ProjectStateSnapshot) -> GateDecision:
        reasons = []
        risk = request.risk_level or "low"

        confidence = float(request.confidence or 0.0)
        if confidence < 0.65:
            risk = _max_risk(risk, "medium")
            reasons.append("目标理解置信度较低")

        if "public_worldview" in request.target_assets and "regenerate" in request.operations and state.has_public_worldview:
            risk = "high"
            reasons.append("将重新生成已有公开世界观")

        if "delete" in request.operations:
            risk = "high"
            reasons.append("包含删除/清空操作")

        if "modify_public_worldview" in request.forbidden_actions:
            reasons.append("用户禁止修改公开世界观")

        if risk == "high":
            return GateDecision(
                action="confirm",
                risk_level="high",
                message="高风险操作需要确认：可能修改 worldviews.json、characters.json、outline.json 或 Canon OS 等核心资产。",
                reasons=reasons or ["检测到高风险目标"],
            )

        if risk == "medium":
            return GateDecision(
                action="preview",
                risk_level="medium",
                message="建议先预览目标链路和约束，再执行。",
                reasons=reasons or ["检测到多目标或约束型任务"],
            )

        return GateDecision(
            action="execute",
            risk_level="low",
            message="目标清晰，可直接执行。",
            reasons=reasons,
        )


def _max_risk(left: str, right: str) -> str:
    rank = {"low": 0, "medium": 1, "high": 2}
    return left if rank.get(left, 0) >= rank.get(right, 0) else right
