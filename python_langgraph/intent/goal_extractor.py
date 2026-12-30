"""Goal fact extraction for intent arbitration."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

from ..core.json_utils import extract_json
from ..core.logger import get_logger
from .capability_registry import normalize_open_intent
from .conversation_state import ConversationState


_logger = get_logger("intent.goal_extractor")

_RISK_ORDER = {"low": 0, "medium": 1, "high": 2}
_VALID_ASSETS = {
    "chapter", "canon_os", "public_worldview", "character_knowledge",
    "characters", "outline", "timeline", "export", "quality",
}
_VALID_OPERATIONS = {"write", "regenerate", "append", "update", "delete", "export", "query"}


@dataclass
class GoalFacts:
    primary_intent: str = ""
    target_assets: List[str] = field(default_factory=list)
    operations: List[str] = field(default_factory=list)
    constraints: List[str] = field(default_factory=list)
    forbidden_actions: List[str] = field(default_factory=list)
    risk_level: str = "low"
    confidence: float = 0.0
    conflicts: List[str] = field(default_factory=list)
    reason: str = ""
    raw_intent: str = ""
    requires_planning: bool = False
    references: List[Dict[str, Any]] = field(default_factory=list)
    source: str = "regex"


async def extract_goal_facts(
    text: str,
    decision: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None,
    model_config: Optional[Dict[str, Any]] = None,
    candidate_intents: Optional[Sequence[str]] = None,
    llm_fn: Optional[Callable[[str, str], Awaitable[str]]] = None,
) -> GoalFacts:
    """Use regex by default and upgrade uncertain goals to structured LLM extraction."""
    context = context or {}
    resolution = ConversationState.from_context(context).resolve(text)
    regex_facts = regex_goal_facts(resolution.resolved_text, decision)
    regex_facts.references = list(resolution.references)
    if resolution.unresolved:
        regex_facts.conflicts = _dedupe(
            regex_facts.conflicts + [resolution.reason]
        )
        regex_facts.confidence = min(regex_facts.confidence, 0.4)
        return regex_facts
    if not should_use_llm_goal_facts(text, regex_facts, candidate_intents or []):
        return regex_facts
    if llm_fn is None and not _has_llm_configuration(model_config or {}):
        return regex_facts

    try:
        llm_facts = await llm_goal_facts(
            resolution.resolved_text,
            context={**context, "resolved_references": resolution.references},
            model_config=model_config or {},
            llm_fn=llm_fn,
        )
        return merge_goal_facts(regex_facts, llm_facts)
    except Exception as exc:
        _logger.warning(f"LLM goal extraction failed, using regex facts: {exc}")
        return regex_facts


def should_use_llm_goal_facts(
    text: str,
    facts: GoalFacts,
    candidate_intents: Sequence[str],
) -> bool:
    if facts.confidence < 0.65:
        return True
    del candidate_intents
    has_constraint_signal = bool(
        re.search(r"不要|别|不能|禁止|只|无需|不用|保持原样|别动|不许", str(text or ""))
    )
    if has_constraint_signal and not facts.constraints and not facts.forbidden_actions:
        return True
    return _is_vague_followup(text)


def _has_llm_configuration(model_config: Dict[str, Any]) -> bool:
    if model_config.get("api_key"):
        return True
    provider = str(model_config.get("provider") or "")
    base_url = str(model_config.get("base_url") or "").lower()
    if provider == "local_openai_compatible" and model_config.get("model"):
        return True
    return base_url.startswith(("http://127.0.0.1", "http://localhost")) and bool(
        model_config.get("model")
    )


def _requires_active_goal(text: str) -> bool:
    compact = re.sub(r"\s+", "", str(text or ""))
    if compact.startswith(("上次那个", "上一个", "之前那个", "按这个", "照这个")):
        return True
    return bool(re.search(r"(^|把|给|对)它", compact))


def _has_active_goal(context: Dict[str, Any]) -> bool:
    for key in ("active_goal", "goal_request", "last_goal"):
        value = context.get(key)
        if isinstance(value, dict) and value:
            return True
        if isinstance(value, str) and value.strip():
            return True
    return False


async def llm_goal_facts(
    text: str,
    context: Dict[str, Any],
    model_config: Dict[str, Any],
    llm_fn: Optional[Callable[[str, str], Awaitable[str]]] = None,
) -> GoalFacts:
    """Extract goal facts as strict JSON using the configured model."""
    system = (
        "你是小说创作系统的目标语义抽取器。只提取用户明确表达或可由上下文可靠解析的事实。"
        "不确定时降低 confidence 并写入 conflicts。只返回 JSON，不要解释。"
    )
    active_goal = context.get("active_goal") or context.get("goal_request") or context.get("last_goal") or {}
    references = context.get("resolved_references") or []
    user = (
        f"用户输入：{text}\n"
        f"当前活动目标：{json.dumps(active_goal, ensure_ascii=False, default=str)[:4000]}\n"
        f"已解析指代：{json.dumps(references, ensure_ascii=False, default=str)[:2000]}\n"
        "返回字段：primary_intent, raw_intent, requires_planning, target_assets, operations, "
        "constraints, forbidden_actions, risk_level, confidence, conflicts, reason。"
        "risk_level 只能是 low/medium/high；所有复数字段必须是字符串数组。"
    )
    if llm_fn is not None:
        response = await llm_fn(system, user)
    else:
        from ..core.llm import acomplete

        response = await acomplete(
            system=system,
            user=user,
            provider=model_config.get("provider", "openai_compatible"),
            api_key=model_config.get("api_key", ""),
            base_url=model_config.get("base_url", ""),
            model=model_config.get("model", "gpt-4o-mini"),
            temperature=0.0,
            proxy=model_config.get("proxy", ""),
        )

    data = extract_json(str(response or ""))
    if not isinstance(data, dict):
        raise ValueError("LLM goal extraction did not return a JSON object")
    return _goal_facts_from_dict(data)


def merge_goal_facts(regex_facts: GoalFacts, llm_facts: GoalFacts) -> GoalFacts:
    """Conservatively merge model facts without lowering deterministic risk."""
    risk = max(
        (regex_facts.risk_level, llm_facts.risk_level),
        key=lambda value: _RISK_ORDER.get(value, 0),
    )
    operations = _dedupe(regex_facts.operations + llm_facts.operations)
    if (
        regex_facts.confidence < 0.65
        and regex_facts.operations == ["query"]
        and any(operation != "query" for operation in llm_facts.operations)
    ):
        operations = [operation for operation in operations if operation != "query"]
    return GoalFacts(
        primary_intent=llm_facts.primary_intent or regex_facts.primary_intent,
        target_assets=_dedupe(regex_facts.target_assets + llm_facts.target_assets),
        operations=operations,
        constraints=_dedupe(regex_facts.constraints + llm_facts.constraints),
        forbidden_actions=_dedupe(regex_facts.forbidden_actions + llm_facts.forbidden_actions),
        risk_level=risk,
        confidence=max(regex_facts.confidence, llm_facts.confidence),
        conflicts=_dedupe(regex_facts.conflicts + llm_facts.conflicts),
        reason=llm_facts.reason or regex_facts.reason,
        raw_intent=llm_facts.raw_intent or regex_facts.raw_intent,
        requires_planning=llm_facts.requires_planning or regex_facts.requires_planning,
        references=list(regex_facts.references or llm_facts.references),
        source="merged",
    )


def regex_goal_facts(text: str, decision: Dict[str, Any]) -> GoalFacts:
    """Extract goal facts with the deterministic v7.5 fast path."""
    raw = str(text or "")
    assets: List[str] = []
    decision_operations: List[str] = []
    for step in decision.get("steps") or []:
        asset = _normalize_asset(step.get("target_asset"))
        if asset:
            assets.append(asset)
        operation = _normalize_operation(step.get("operation"))
        if operation:
            decision_operations.append(operation)

    checks = [
        ("canon_os", [r"隐藏.*世界观", r"隐藏.*设定", r"Canon\s*OS", r"canon", r"真相", r"秘密", r"伏笔"]),
        ("character_knowledge", [r"角色认知", r"人物认知", r"主角认知", r"知道什么", r"认知"]),
        ("public_worldview", [r"公开世界观", r"公开.*设定", r"worldviews?\.json", r"世界观"]),
        ("characters", [r"角色", r"人物", r"主角", r"配角"]),
        ("outline", [r"大纲", r"提纲"]),
        ("timeline", [r"时间线", r"时间轴"]),
        ("chapter", [r"下一章", r"第[一二三四五六七八九十百千\d]+章", r"写.*章", r"续写", r"正文"]),
        ("export", [r"导出", r"导出.*小说"]),
    ]
    for asset, patterns in checks:
        if any(re.search(pattern, raw, re.IGNORECASE) for pattern in patterns):
            assets.append(asset)
    assets = _dedupe(assets)

    operations: List[str] = list(decision_operations)
    if any(word in raw for word in ["删除", "移除", "清空"]):
        operations.append("delete")
    readonly = bool(re.search(r"(不要|别|禁止|不能).{0,8}(修改|改动|写入|覆盖)", raw))
    if any(word in raw for word in ["重新生成", "重写", "重做", "覆盖"]):
        operations.append("regenerate")
    if any(word in raw for word in ["补充", "补进", "加入", "添加", "完善", "写入"]):
        operations.append("append")
    if not readonly and any(word in raw for word in ["修改", "改成", "调整", "更新"]):
        operations.append("update")
    if (
        not readonly
        and "delete" not in operations
        and ("chapter" in assets or any(word in raw for word in ["写", "续写", "正文"]))
    ):
        operations.append("write")
    if "export" in assets:
        operations.append("export")
    operations = _dedupe(operations or ["query"])

    forbidden: List[str] = []
    constraints: List[str] = []
    if _forbids_public_worldview_change(raw):
        forbidden.append("modify_public_worldview")
        constraints.append("public_worldview_readonly")
    if "只" in raw and "canon_os" in assets:
        constraints.append("limit_changes_to_requested_assets")
    if any(word in raw for word in ["不要泄露", "不能提前揭露", "禁止揭露"]):
        constraints.append("no_early_truth_reveal")
    if any(word in raw for word in ["不要覆盖", "别覆盖"]):
        forbidden.append("overwrite_existing_assets")
    if any(word in raw for word in ["不要重新生成角色", "别重新生成角色"]):
        forbidden.append("regenerate_characters")
    if readonly:
        forbidden.append("no_modify_assets")
        constraints.append("readonly_analysis")

    risk = "low"
    if "delete" in operations or any(word in raw for word in ["清空", "覆盖全部"]):
        risk = "high"
    elif "regenerate" in operations and any(
        asset in assets for asset in ["public_worldview", "characters", "outline", "timeline", "canon_os"]
    ):
        risk = "high"
    elif forbidden or len(assets) >= 3:
        risk = "medium"

    confidence = _regex_confidence(assets, operations, raw)
    try:
        decision_confidence = float(decision.get("confidence") or 0.0)
    except (TypeError, ValueError):
        decision_confidence = 0.0
    if decision_confidence >= 0.8 and assets and operations != ["query"]:
        confidence = max(confidence, min(decision_confidence, 0.9))
    return GoalFacts(
        target_assets=assets,
        operations=operations,
        constraints=_dedupe(constraints),
        forbidden_actions=_dedupe(forbidden),
        risk_level=risk,
        confidence=confidence,
        reason=str(decision.get("reason") or ""),
        source="regex",
    )


def _goal_facts_from_dict(data: Dict[str, Any]) -> GoalFacts:
    risk = str(data.get("risk_level") or "low").lower()
    if risk not in _RISK_ORDER:
        risk = "medium"
    try:
        confidence = min(1.0, max(0.0, float(data.get("confidence") or 0.0)))
    except (TypeError, ValueError):
        confidence = 0.0
    raw_primary = str(data.get("primary_intent") or "").strip().lower()
    primary_intent = normalize_open_intent(raw_primary)
    raw_intent = str(data.get("raw_intent") or "").strip()
    if primary_intent == "creative_edit" and not raw_intent and raw_primary != "creative_edit":
        raw_intent = raw_primary
    return GoalFacts(
        primary_intent=primary_intent,
        target_assets=[item for item in _string_list(data.get("target_assets")) if item in _VALID_ASSETS],
        operations=[item for item in _string_list(data.get("operations")) if item in _VALID_OPERATIONS],
        constraints=_string_list(data.get("constraints")),
        forbidden_actions=_string_list(data.get("forbidden_actions")),
        risk_level=risk,
        confidence=confidence,
        conflicts=_string_list(data.get("conflicts")),
        reason=str(data.get("reason") or ""),
        raw_intent=raw_intent,
        requires_planning=bool(data.get("requires_planning", False)) or primary_intent == "creative_edit",
        references=[dict(item) for item in data.get("references", []) if isinstance(item, dict)],
        source="llm",
    )


def _string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return _dedupe([str(item) for item in value if isinstance(item, (str, int, float))])


def _is_vague_followup(text: str) -> bool:
    compact = re.sub(r"\s+", "", str(text or ""))
    return compact in {"继续", "下一步", "接着", "接着来", "开始吧", "按这个来"} or compact.startswith(
        ("继续后续", "继续剩下", "接着继续", "上次那个")
    )


def _normalize_asset(asset: Any) -> str:
    mapping = {
        "worldview": "public_worldview",
        "canon_os": "canon_os",
        "characters": "characters",
        "character": "characters",
        "chapter": "chapter",
        "outline": "outline",
        "timeline": "timeline",
        "quality": "quality",
    }
    return mapping.get(str(asset or ""), "")


def _normalize_operation(operation: Any) -> str:
    value = str(operation or "").strip().lower()
    if value == "generate":
        return "write"
    return value if value in _VALID_OPERATIONS else ""


def _forbids_public_worldview_change(text: str) -> bool:
    patterns = [
        r"(不要|别|禁止|不能|无需|不用).{0,8}(动|改|修改|重新生成|覆盖).{0,8}(公开世界观|世界观)",
        r"(公开世界观|worldviews?\.json).{0,8}(不要|别|禁止|不能).{0,8}(动|改|修改|覆盖)",
        r"只.{0,12}(隐藏设定|隐藏世界观|Canon\s*OS|canon).{0,12}(不要|别|禁止|不能)?.{0,8}(公开世界观|世界观)",
    ]
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)


def _regex_confidence(assets: List[str], operations: List[str], text: str) -> float:
    strong_patterns = [
        r"(?:写|续写|撰写|生成)第[一二三四五六七八九十百千\d]+章",
        r"(?:删除|移除)第[一二三四五六七八九十百千\d]+章",
        r"(?:重写|改写|润色)第[一二三四五六七八九十百千\d]+章",
        r"(?:补充|更新|写入).{0,8}(?:隐藏世界观|隐藏设定|Canon\s*OS|canon)",
        r"(?:生成|创建|重新生成).{0,6}(?:世界观|角色|时间线|大纲)",
        r"(?:检查|分析|总结).{0,8}(?:本章|这一章|第[一二三四五六七八九十百千\d]+章|正文)",
    ]
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in strong_patterns):
        return 0.9
    if not assets:
        return 0.0
    if operations and operations != ["query"]:
        return 0.6
    if any(word in text for word in ["检查", "分析", "总结", "查询", "看看"]):
        return 0.82
    return 0.55


def _dedupe(items: List[str]) -> List[str]:
    seen = set()
    result: List[str] = []
    for item in items:
        value = str(item or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result
