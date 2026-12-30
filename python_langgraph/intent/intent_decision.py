"""Structured intent decision layer.

This layer decides which asset the user wants to operate on before the older
router/planner logic runs. It is deliberately conservative: when it is sure
about the target asset, downstream code must obey the decision.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List

from . import intent_rules as _rules


@dataclass
class IntentStep:
    intent: str
    target_asset: str
    operation: str = "generate"
    content_type: str = ""
    depends_on: List[str] = field(default_factory=list)
    allow_overwrite: bool = False
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent,
            "target_asset": self.target_asset,
            "operation": self.operation,
            "content_type": self.content_type,
            "depends_on": self.depends_on,
            "allow_overwrite": self.allow_overwrite,
            "description": self.description,
        }


@dataclass
class IntentDecision:
    primary_intent: str = "chat"
    target_asset: str = "chat"
    operation: str = "query"
    content_type: str = ""
    should_write_chapter: bool = False
    should_generate_public_worldview: bool = False
    should_update_canon: bool = False
    confidence: float = 0.0
    reason: str = ""
    final_instruction: str = ""
    all_intents: List[str] = field(default_factory=list)
    steps: List[IntentStep] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primary_intent": self.primary_intent,
            "target_asset": self.target_asset,
            "operation": self.operation,
            "content_type": self.content_type,
            "should_write_chapter": self.should_write_chapter,
            "should_generate_public_worldview": self.should_generate_public_worldview,
            "should_update_canon": self.should_update_canon,
            "confidence": self.confidence,
            "reason": self.reason,
            "final_instruction": self.final_instruction,
            "all_intents": self.all_intents or [self.primary_intent],
            "steps": [step.to_dict() for step in self.steps],
        }


def final_user_instruction(text: str) -> str:
    """Return the last explicit user instruction from a long brief."""
    text = str(text or "").strip()
    if not text:
        return ""
    parts = [p.strip() for p in re.split(r"[\n。！？?]+", text) if p.strip()]
    return parts[-1] if parts else text


def decide_intent(text: str, context: Dict[str, Any] | None = None) -> IntentDecision:
    """Decide the target asset and operation for a user request.

    The main guarantee: hidden-world/canon requests never fall through to the
    public worldview generator just because they contain the word "世界观".
    """
    context = context or {}
    full = str(text or "").strip()
    final = final_user_instruction(full)
    probe = final or full

    if not full:
        return IntentDecision(
            primary_intent="chat",
            target_asset="chat",
            operation="query",
            confidence=1.0,
            reason="空输入",
            final_instruction=final,
            all_intents=["chat"],
        )

    steps = _detect_steps(full, final)
    if len(steps) > 1:
        primary = steps[0].intent
        all_intents = [step.intent for step in steps]
        return IntentDecision(
            primary_intent=primary,
            target_asset=steps[0].target_asset,
            operation=steps[0].operation,
            content_type=steps[0].content_type,
            should_write_chapter=any(step.intent == "write_chapter" for step in steps),
            should_generate_public_worldview=any(step.intent == "generate_worldview" for step in steps),
            should_update_canon=any(step.intent == "update_canon" for step in steps),
            confidence=_rules.CONFIDENCE["multi_step"],
            reason="用户请求包含多个明确任务，已生成多步骤计划",
            final_instruction=final,
            all_intents=all_intents,
            steps=steps,
        )
    if len(steps) == 1 and steps[0].intent == "delete_chapter":
        step = steps[0]
        return IntentDecision(
            primary_intent="delete_chapter",
            target_asset="chapter",
            operation="delete",
            content_type="chapter_record",
            should_write_chapter=False,
            confidence=_rules.CONFIDENCE["delete_chapter"],
            reason="最后指令明确要求删除指定章节",
            final_instruction=final,
            all_intents=["delete_chapter"],
            steps=steps,
        )

    hidden_patterns = _rules.HIDDEN_PATTERNS
    if any(re.search(pattern, probe, re.IGNORECASE) for pattern in hidden_patterns):
        return IntentDecision(
            primary_intent="update_canon",
            target_asset="canon_os",
            operation=_operation_from_text(probe, default="append"),
            content_type="hidden_worldview",
            should_write_chapter=False,
            should_generate_public_worldview=False,
            should_update_canon=True,
            confidence=_rules.CONFIDENCE["canon_explicit"],
            reason="用户明确操作隐藏世界观/Canon OS，应写入 Canon OS",
            final_instruction=final,
            all_intents=["update_canon"],
            steps=[IntentStep(
                intent="update_canon",
                target_asset="canon_os",
                operation=_operation_from_text(probe, default="append"),
                content_type="hidden_worldview",
                description=probe,
            )],
        )

    if _is_explicit_write_request(probe):
        return IntentDecision(
            primary_intent="write_chapter",
            target_asset="chapter",
            operation=_operation_from_text(probe, default="generate"),
            content_type="chapter_text",
            should_write_chapter=True,
            confidence=_rules.CONFIDENCE["write_chapter"],
            reason="最后指令明确要求写章节/正文",
            final_instruction=final,
            all_intents=["write_chapter"],
            steps=[IntentStep(
                intent="write_chapter",
                target_asset="chapter",
                operation=_operation_from_text(probe, default="generate"),
                content_type="chapter_text",
                description=probe,
            )],
        )

    structure_checks = _rules.build_structure_checks()
    for intent, asset, content_type, patterns in structure_checks:
        if any(re.search(pattern, probe) for pattern in patterns):
            return IntentDecision(
                primary_intent=intent,
                target_asset=asset,
                operation=_operation_from_text(probe, default="generate"),
                content_type=content_type,
                should_write_chapter=False,
                should_generate_public_worldview=intent == "generate_worldview",
                confidence=_rules.CONFIDENCE["structure_generate"],
                reason=f"最后指令明确操作 {asset}",
                final_instruction=final,
                all_intents=[intent],
                steps=[IntentStep(
                    intent=intent,
                    target_asset=asset,
                    operation=_operation_from_text(probe, default="generate"),
                    content_type=content_type,
                    description=probe,
                )],
            )

    if "隐藏世界观" in full or "隐藏的世界观" in full or "隐藏设定" in full:
        return IntentDecision(
            primary_intent="update_canon",
            target_asset="canon_os",
            operation="append",
            content_type="hidden_worldview",
            should_update_canon=True,
            confidence=_rules.CONFIDENCE["canon_fallback"],
            reason="全文包含隐藏世界观，优先写入 Canon OS",
            final_instruction=final,
            all_intents=["update_canon"],
            steps=[IntentStep(
                intent="update_canon",
                target_asset="canon_os",
                operation="append",
                content_type="hidden_worldview",
                description=probe,
            )],
        )

    return IntentDecision(
        primary_intent="",
        target_asset="unknown",
        operation="unknown",
        confidence=0.0,
        reason="结构化裁决无高置信结果，交给旧路由",
        final_instruction=final,
        all_intents=[],
    )


def _operation_from_text(text: str, default: str) -> str:
    if any(word in text for word in ["删除", "移除", "删掉", "去掉", "清理", "清除"]):
        return "delete"
    if any(word in text for word in ["修改", "改成", "调整"]):
        return "update"
    if any(word in text for word in ["补充", "加入", "添加", "完善", "写入"]):
        return "append"
    if any(word in text for word in ["重新生成", "重写", "重做"]):
        return "regenerate"
    return default


def _detect_steps(full: str, final: str) -> List[IntentStep]:
    """Detect explicit multi-step requests from the final instruction first."""
    source = final or full
    fragments = _split_step_fragments(source)
    steps: List[IntentStep] = []
    for fragment in fragments:
        step = _step_from_fragment(fragment)
        if step and step.intent not in [s.intent for s in steps]:
            if steps:
                step.depends_on = [steps[-1].intent]
            steps.append(step)
    return steps


def _split_step_fragments(text: str) -> List[str]:
    text = str(text or "").strip()
    if not text:
        return []
    normalized = re.sub(r"[，,；;。！？?]+", "，", text)
    parts = re.split(r"(?:先|再|然后|之后|接着|并且|同时|以及|和|、)", normalized)
    return [part.strip(" ，") for part in parts if part.strip(" ，")]


def _step_from_fragment(fragment: str) -> IntentStep | None:
    if not fragment:
        return None
    if _is_delete_chapter_request(fragment):
        return IntentStep(
            intent="delete_chapter",
            target_asset="chapter",
            operation="delete",
            content_type="chapter_record",
            description=fragment,
        )
    checks = _rules.build_step_checks()
    for intent, asset, content_type, patterns in checks:
        if any(re.search(pattern, fragment, re.IGNORECASE) for pattern in patterns):
            return IntentStep(
                intent=intent,
                target_asset=asset,
                operation=_operation_from_text(fragment, default="append" if intent == "update_canon" else "generate"),
                content_type=content_type,
                allow_overwrite=any(word in fragment for word in ["重新", "重写", "覆盖"]),
                description=fragment,
            )
    return None


def _is_delete_chapter_request(text: str) -> bool:
    text = str(text or "")
    if not text:
        return False
    delete_words = ["删除", "移除", "删掉", "去掉", "清理", "清除"]
    if not any(word in text for word in delete_words):
        return False
    return bool(re.search(r"第\s*[一二两三四五六七八九十百千零〇\d]+\s*章", text) or re.search(r"\bchapter[\s_-]*0*\d+\b", text, re.IGNORECASE))


def _is_explicit_write_request(text: str) -> bool:
    if _is_delete_chapter_request(text):
        return False
    structure_only = [
        r"生成.*世界观",
        r"补充.*隐藏.*世界观",
        r"完善.*隐藏.*世界观",
        r"生成.*角色",
        r"生成.*大纲",
        r"生成.*时间线",
    ]
    if any(re.search(pattern, text) for pattern in structure_only):
        return False
    patterns = [
        r"写第[一二三四五六七八九十百千\d]+章",
        r"生成第[一二三四五六七八九十百千\d]+章",
        r"撰写第[一二三四五六七八九十百千\d]+章",
        r"写.*正文",
        r"续写",
        r"继续写",
    ]
    return any(re.search(pattern, text) for pattern in patterns)
