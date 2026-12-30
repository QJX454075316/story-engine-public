"""
意图识别模块 — 委托给 IntentRouter (v6 意图识别系统)

LLM 优先 + 正则回退。plan() 向后兼容旧接口。
"""

import re
import json
from typing import Dict, Optional
from .core.logger import get_logger as _get_logger

_logger = _get_logger("planner")

from .core.agent_state import Intent
from .intent.decision_packet import IntentArbiter
from .intent.intent_decision import decide_intent
from .intent.intent_router import IntentRouter, IntentResult, KNOWN_INTENTS, INTENT_DESCRIPTIONS

# 向后兼容旧引用
SKILL_KEYWORDS = IntentRouter.KEYWORD_PATTERNS


# ---- 模块级单例 ----

_router = IntentRouter()


def detect_skill_by_name(text: str) -> Optional[str]:
    """检测用户是否明确指定了技能名称 (向后兼容)"""
    return _router._detect_skill_by_name(text)


def build_classification_prompt(text: str) -> tuple:
    """构建 LLM 分类 prompt (向后兼容)"""
    return (
        _router._build_classification_system(),
        _router._build_classification_user(text),
    )


def regex_plan(text: str) -> Dict[str, str]:
    """基于正则关键词的意图识别 (向后兼容)"""
    result = _router._regex_route(text)
    return _router.to_legacy_dict(result)


async def plan(
    text: str,
    model_config: Optional[Dict] = None,
    context: Optional[Dict] = None,
) -> Dict:
    """意图识别主函数 — 委托给 IntentRouter (v6)

    Args:
        text: 用户输入文本
        model_config: 模型配置字典（可选）
        context: 项目上下文（可选，供 ContextAwareRouter 使用）

    Returns:
        Dict with keys: intent (主意图), intents (全部意图列表), detail
    """
    decision = decide_intent(text, context)
    if decision.confidence >= 0.8 and decision.primary_intent:
        decision_packet = await IntentArbiter(_router).decide(
            text,
            model_config or {},
            context or {},
            intent_decision=decision,
        )
        _logger.info(
            f"IntentDecision: {decision.primary_intent} -> {decision.target_asset} "
            f"(confidence={decision.confidence:.2f}) {decision.reason}"
        )
        return {
            "intent": decision.primary_intent,
            "intents": decision.all_intents or [decision.primary_intent],
            "detail": text,
            "decision": decision.to_dict(),
            "decision_packet": decision_packet.to_dict(),
        }

    # 如果提供了 context，启用上下文感知路由
    if context:
        from .intent.context_aware_router import ContextAwareRouter
        result = await ContextAwareRouter(_router).route(text, context, model_config)
    else:
        result = await _router.route(text, model_config)

    decision_packet = await IntentArbiter(_router).decide(
        text,
        model_config or {},
        context or {},
        intent_decision=decision,
        router_result=result,
    )
    descs = " → ".join(INTENT_DESCRIPTIONS.get(i, i) for i in result.all_actions)
    _logger.info(f"{result.domain.value}:{result.action} "
          f"(confidence={result.confidence:.2f}) → {descs}")

    legacy = _router.to_legacy_dict(result)
    legacy["decision_packet"] = decision_packet.to_dict()
    return legacy
