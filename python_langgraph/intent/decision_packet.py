"""Unified decision packet and arbitration for intent routing.

This module is the first v7.5 consolidation layer. It does not replace the
existing routers yet; it wraps their outputs into one stable, explainable shape
that downstream gates and runners can consume.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import re

from .intent_decision import IntentDecision, decide_intent
from .intent_router import IntentResult, IntentRouter
from .conflict_rules import detect_conflicts
from .goal_extractor import extract_goal_facts
from .semantic_frame import SemanticFrame


INTENT_LABELS = {
    "write_chapter": "继续写章节",
    "rewrite_text": "改写现有文本",
    "update_canon": "更新隐藏设定",
    "generate_worldview": "生成公开世界观",
    "generate_roles": "生成角色设定",
    "generate_outline": "生成大纲",
    "generate_timeline": "生成时间线",
    "check_consistency": "检查一致性",
}


@dataclass
class DecisionPacket:
    primary_intent: str = "chat"
    candidate_intents: List[str] = field(default_factory=list)
    target_assets: List[str] = field(default_factory=list)
    operations: List[str] = field(default_factory=list)
    constraints: List[str] = field(default_factory=list)
    forbidden_actions: List[str] = field(default_factory=list)
    risk_level: str = "low"
    confidence: float = 0.0
    ambiguity_reasons: List[str] = field(default_factory=list)
    requires_clarification: bool = False
    clarification: Dict[str, Any] = field(default_factory=dict)
    execution_contract: Dict[str, Any] = field(default_factory=dict)
    execution_steps: List[Dict[str, Any]] = field(default_factory=list)
    source_votes: List[Dict[str, Any]] = field(default_factory=list)
    final_reason: str = ""
    raw_intent: str = ""
    requires_planning: bool = False
    references: List[Dict[str, Any]] = field(default_factory=list)
    source: str = "regex"
    semantic_frame: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primary_intent": self.primary_intent,
            "candidate_intents": list(self.candidate_intents),
            "target_assets": list(self.target_assets),
            "operations": list(self.operations),
            "constraints": list(self.constraints),
            "forbidden_actions": list(self.forbidden_actions),
            "risk_level": self.risk_level,
            "confidence": self.confidence,
            "ambiguity_reasons": list(self.ambiguity_reasons),
            "requires_clarification": self.requires_clarification,
            "clarification": dict(self.clarification),
            "execution_contract": dict(self.execution_contract),
            "execution_steps": [dict(step) for step in self.execution_steps],
            "source_votes": [dict(vote) for vote in self.source_votes],
            "final_reason": self.final_reason,
            "raw_intent": self.raw_intent,
            "requires_planning": self.requires_planning,
            "references": [dict(item) for item in self.references],
            "source": self.source,
            "semantic_frame": dict(self.semantic_frame),
        }


class IntentArbiter:
    """Combine existing intent layers into a conservative DecisionPacket."""

    def __init__(self, router: Optional[IntentRouter] = None):
        self.router = router or IntentRouter()

    async def decide(
        self,
        text: str,
        model_config: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
        intent_decision: Optional[IntentDecision] = None,
        router_result: Optional[IntentResult] = None,
        goal_request: Optional[Any] = None,
    ) -> DecisionPacket:
        context = context or {}
        decision = intent_decision or decide_intent(text, context)
        route = router_result or await self.router.route(text, model_config or {})
        candidates = _dedupe(
            list(decision.all_intents or [])
            + list(getattr(route, "all_actions", []) or [])
        )
        goal = goal_request or await extract_goal_facts(
            text,
            decision.to_dict(),
            context=context,
            model_config=model_config or {},
            candidate_intents=candidates,
        )

        source_votes = [
            {
                "source": "intent_decision",
                "intent": decision.primary_intent,
                "confidence": float(decision.confidence or 0.0),
                "reason": decision.reason,
            },
            {
                "source": "intent_router",
                "intent": route.action,
                "confidence": float(route.confidence or 0.0),
                "reason": route.detail,
            },
            {
                "source": "goal_interpreter",
                "intent": getattr(goal, "goal_type", "goal_facts"),
                "confidence": float(goal.confidence or 0.0),
                "reason": goal.reason,
            },
        ]

        primary = self._primary_intent(decision, route, goal)
        candidates = _dedupe(candidates + ([primary] if primary else []))
        confidence = self._confidence(decision, route, goal)
        # 裸技能名输入（generate_timeline 等）意图完全无歧义；goal 事实抽取
        # 通常为空，若按 0.45 惩罚会误触发 needs_clarification 卡住链路。
        explicit_skill = self._is_explicit_skill_name(text, primary)
        if explicit_skill:
            confidence = max(confidence, 0.95)
        ambiguity = self._ambiguity_reasons(
            confidence, candidates, goal, source_votes,
            explicit_skill=explicit_skill,
        )
        clarification = self._clarification(text, primary, candidates, goal, ambiguity)
        source = str(getattr(goal, "source", "regex") or "regex")
        raw_intent = str(
            getattr(goal, "raw_intent", "")
            or getattr(route, "raw_intent", "")
            or ""
        )
        requires_planning = bool(
            primary == "creative_edit"
            or getattr(goal, "requires_planning", False)
            or getattr(route, "requires_planning", False)
        )
        frame = SemanticFrame(
            primary_intent=primary or "chat",
            candidate_intents=candidates or ["chat"],
            target_assets=list(goal.target_assets),
            operations=list(goal.operations),
            constraints=list(goal.constraints),
            forbidden_actions=list(goal.forbidden_actions),
            risk_level=goal.risk_level or "low",
            confidence=confidence,
            raw_intent=raw_intent,
            requires_planning=requires_planning,
            references=list(getattr(goal, "references", []) or []),
            source=source,
            conflicts=list(getattr(goal, "conflicts", []) or []),
            reason=self._final_reason(decision, route, goal, ambiguity),
        )

        return DecisionPacket(
            primary_intent=primary or "chat",
            candidate_intents=candidates or ["chat"],
            target_assets=list(goal.target_assets),
            operations=list(goal.operations),
            constraints=list(goal.constraints),
            forbidden_actions=list(goal.forbidden_actions),
            risk_level=goal.risk_level or "low",
            confidence=confidence,
            ambiguity_reasons=ambiguity,
            requires_clarification=bool(ambiguity),
            clarification=clarification,
            execution_contract=_execution_contract(goal),
            execution_steps=[
                dict(step) for step in (decision.to_dict().get("steps") or [])
                if isinstance(step, dict)
            ],
            source_votes=source_votes,
            final_reason=frame.reason,
            raw_intent=raw_intent,
            requires_planning=requires_planning,
            references=list(frame.references),
            source=source,
            semantic_frame=frame.to_dict(),
        )

    def _primary_intent(self, decision: IntentDecision, route: IntentResult, goal: Any) -> str:
        semantic_intent = str(getattr(goal, "primary_intent", "") or "").strip()
        if semantic_intent and getattr(goal, "source", "regex") in {"llm", "merged"}:
            return semantic_intent
        if decision.primary_intent == "write_chapter" and route.action == "rewrite_text":
            return "rewrite_text"
        if decision.primary_intent and float(decision.confidence or 0.0) >= 0.8:
            return decision.primary_intent
        return route.action or decision.primary_intent or "chat"

    @staticmethod
    def _is_explicit_skill_name(text: str, primary: str) -> bool:
        """User typed exactly a known intent/skill name that matches the arbitration."""
        from .intent_router import KNOWN_INTENTS

        normalized = (text or "").strip().lower()
        return bool(normalized) and normalized in KNOWN_INTENTS and normalized == (primary or "").lower()

    def _confidence(
        self,
        decision: IntentDecision,
        route: IntentResult,
        goal: Any,
    ) -> float:
        intent_scores = [
            value for value in (
                float(decision.confidence or 0.0),
                float(route.confidence or 0.0),
            )
            if value > 0
        ]
        intent_confidence = (
            sum(intent_scores) / len(intent_scores) if intent_scores else 0.0
        )
        goal_confidence = float(goal.confidence or 0.0)
        if goal_confidence <= 0:
            return round(intent_confidence * 0.45, 3)
        return round((goal_confidence * 0.6) + (intent_confidence * 0.4), 3)

    def _ambiguity_reasons(
        self,
        confidence: float,
        candidates: List[str],
        goal: Any,
        source_votes: Optional[List[Dict[str, Any]]] = None,
        explicit_skill: bool = False,
    ) -> List[str]:
        reasons: List[str] = []
        if explicit_skill:
            # 裸技能名没有目标对象可供抽取，低 goal 置信度是常态而非歧义。
            pass
        elif confidence < 0.65:
            reasons.append("目标理解置信度较低")
        elif float(getattr(goal, "confidence", 0.0) or 0.0) < 0.65:
            reasons.append("目标对象和操作理解置信度较低")
        reasons.extend(detect_conflicts(
            goal,
            candidates,
            confidence,
            source_votes=source_votes,
        ))
        return _dedupe(reasons)

    def _clarification(
        self,
        text: str,
        primary: str,
        candidates: List[str],
        goal: Any,
        ambiguity: List[str],
    ) -> Dict[str, Any]:
        if not ambiguity:
            return {}

        options: List[Dict[str, Any]] = []
        if "regenerate" in goal.operations and "overwrite_existing_assets" in goal.forbidden_actions:
            options.extend([
                {
                    "id": "rewrite_as_draft",
                    "label": "生成改写草稿，不覆盖旧章节",
                    "intent": "rewrite_text",
                    "operation": "regenerate",
                    "risk_level": "medium",
                },
                {
                    "id": "write_new_chapter",
                    "label": "作为新章节继续写",
                    "intent": "write_chapter",
                    "operation": "write",
                    "risk_level": "low",
                },
            ])

        if _is_vague_followup(text):
            options.extend([
                {
                    "id": "continue_chapter",
                    "label": "继续写下一章",
                    "intent": "write_chapter",
                    "operation": "write",
                    "risk_level": "low",
                },
                {
                    "id": "continue_last_goal",
                    "label": "继续上一个目标",
                    "intent": "resume_goal",
                    "operation": "resume",
                    "risk_level": "medium",
                },
            ])

        for intent in candidates:
            if intent and intent != "chat":
                options.append({
                    "id": f"use_{intent}",
                    "label": INTENT_LABELS.get(intent, intent),
                    "intent": intent,
                    "operation": _operation_for_intent(intent),
                    "risk_level": goal.risk_level or "low",
                })

        options = _dedupe_options(options)
        if not options:
            options = [
                {
                    "id": "clarify_goal",
                    "label": "补充你想让我操作的对象和动作",
                    "intent": primary or "chat",
                    "operation": "clarify",
                    "risk_level": "low",
                }
            ]

        return {
            "prompt": "请选择要执行的方向，或补充更具体的目标。",
            "default_action": "ask_user",
            "reasons": list(ambiguity),
            "options": options,
        }

    def _final_reason(
        self,
        decision: IntentDecision,
        route: IntentResult,
        goal: Any,
        ambiguity: List[str],
    ) -> str:
        if ambiguity:
            return "；".join(ambiguity)
        if decision.reason:
            return decision.reason
        if goal.reason:
            return goal.reason
        return f"{route.domain.value}:{route.action}"


def _dedupe(items: List[str]) -> List[str]:
    seen = set()
    result: List[str] = []
    for item in items:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _dedupe_options(options: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    result: List[Dict[str, Any]] = []
    for option in options:
        key = str(option.get("id") or option.get("intent") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(option)
    return result


def _is_vague_followup(text: str) -> bool:
    compact = re.sub(r"\s+", "", str(text or ""))
    return compact in {"继续", "下一步", "接着", "接着来", "开始吧", "按这个来"} or compact.startswith(
        ("继续后续", "继续剩下", "接着继续")
    )


def _operation_for_intent(intent: str) -> str:
    if intent in {"write_chapter", "generate_worldview", "generate_roles", "generate_outline", "generate_timeline"}:
        return "generate"
    if intent in {"rewrite_text", "update_canon"}:
        return "update"
    if intent in {"check_consistency", "summarize_chapter", "analyze_chapter"}:
        return "query"
    return "execute"


def _execution_contract(goal: Any) -> Dict[str, Any]:
    return {
        "target_assets": list(getattr(goal, "target_assets", []) or []),
        "constraints": list(getattr(goal, "constraints", []) or []),
        "forbidden_actions": list(getattr(goal, "forbidden_actions", []) or []),
        "risk_level": str(getattr(goal, "risk_level", "low") or "low"),
    }
