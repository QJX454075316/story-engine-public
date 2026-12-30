"""
IntentRouter — 意图检测独立模块
只回答「用户想干什么」，不回答「怎么做」

职责分离:
  IntentRouter: 检测意图 (domain + action)
  GoalAnalyzer: 理解目标 (genre + volume + subtasks)
  TaskPlanner:  拆解任务 (tasks + dependencies)
"""

import re
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional
from ..core.logger import get_logger as _get_logger
from .capability_registry import normalize_open_intent
from . import intent_rules as _rules
_logger = _get_logger("intent.intent_router")



class IntentDomain(str, Enum):
    NOVEL = "novel"           # 小说创作 (写章节、生成设定等)
    ANALYSIS = "analysis"     # 分析/查询 (总结、检查、分析)
    MANAGEMENT = "management" # 作品管理 (创建、修改、拆分)
    CHAT = "chat"             # 闲聊


@dataclass
class IntentResult:
    """IntentRouter 输出 — 只描述用户想做什么"""
    domain: IntentDomain
    action: str               # 主意图 (write_chapter, generate_roles, ...)
    confidence: float         # 0.0 - 1.0
    detail: str               # 原始用户输入
    all_actions: List[str] = field(default_factory=list)
    raw_intent: str = ""
    target_assets: List[str] = field(default_factory=list)
    requires_planning: bool = False

    def is_multi(self) -> bool:
        return len(self.all_actions) > 1


# 领域映射 — 从 intent_rules 单一真相源派生（action → domain 枚举）
DOMAIN_MAP: Dict[str, IntentDomain] = {
    intent_id: IntentDomain(rule.domain)
    for intent_id, rule in _rules.INTENT_RULES.items()
}

KNOWN_INTENTS = set(DOMAIN_MAP.keys())

# 展示文案 — 从 intent_rules 单一真相源派生
INTENT_DESCRIPTIONS: Dict[str, str] = dict(_rules.INTENT_DESCRIPTIONS)


class IntentRouter:
    """意图路由 — LLM优先 + 正则回退"""

    KEYWORD_PATTERNS: Dict[str, str] = _rules.build_keyword_patterns()

    COMPOUND_PATTERNS = _rules.COMPOUND_RULES

    # 可命名技能 = 全部意图去掉 chat/creative_edit（开放意图不走命名快路径）
    _NON_NAMEABLE = frozenset({"chat", "creative_edit"})

    def __init__(self):
        names = [i for i in _rules.INTENT_RULES if i not in self._NON_NAMEABLE]
        self._skill_pattern = re.compile(
            r'(' + '|'.join(names) + r')', re.IGNORECASE
        )

    async def route(
        self, text: str, model_config: Optional[Dict] = None
    ) -> IntentResult:
        """意图检测主入口 — LLM优先 + 正则回退"""
        text = (text or "").strip()
        if not text:
            return IntentResult(
                domain=IntentDomain.CHAT, action="chat",
                confidence=1.0, detail="空输入"
            )

        # 1. 快路径: 用户显式指定技能名
        named = self._detect_skill_by_name(text)
        if named:
            domain = DOMAIN_MAP.get(named, IntentDomain.CHAT)
            return IntentResult(
                domain=domain, action=named,
                confidence=_rules.CONFIDENCE["named_skill"], detail=text, all_actions=[named]
            )

        llm_ok = bool(model_config) and self._has_llm_configuration(model_config)

        # 2. strong 快路径 —— 仅当"非(复合 ∧ llm_ok)"时抢答，复合输入让位 LLM
        yielded_strong = llm_ok and self._looks_compound(text)
        if not yielded_strong:
            strong = self._strong_regex_route(text)
            if strong:
                return strong

        # 3. LLM 主判据 —— 自评信心低于阈值则回退正则
        if llm_ok:
            try:
                result = await self._llm_classify(text, model_config)
                if result and result.confidence >= _rules.CONFIDENCE["llm_accept_threshold"]:
                    return result
            except Exception as e:
                _logger.error(f"LLM classification failed (%s), falling back to regex", e)

            # LLM 未能给出可用结果 —— 退回与「无 LLM」完全等价的路径。
            # 让位时跳过的 strong 必须在此补跑：_regex_route 并非 strong 的超集，
            # delete_chapter 有强锚点却无 keyword 兜底，漏跑会让「删除第五章，然后写
            # 第六章」在 LLM 故障时静默变成 write_chapter —— 破坏性意图被丢弃。
            if yielded_strong:
                strong = self._strong_regex_route(text)
                if strong:
                    return strong

        # 4. 正则回退
        return self._regex_route(text)

    @staticmethod
    def _looks_compound(text: str) -> bool:
        """高精度复合判定 —— 保守，宁可漏判不可误判。

        命中 >=2 个不同 strong 锚点，或命中任一 COMPOUND_PATTERNS，即视为复合。
        用于让 strong 快路径对多意图输入让位给 LLM。
        """
        hits = {
            action
            for action, pattern in _rules.build_strong_anchors()
            if re.search(pattern, text, re.IGNORECASE)
        }
        if len(hits) >= 2:
            return True
        return any(re.search(pattern, text) for pattern, _ in _rules.COMPOUND_RULES)

    @staticmethod
    def _strong_regex_route(text: str) -> Optional[IntentResult]:
        anchors = _rules.build_strong_anchors()
        for action, pattern in anchors:
            if re.search(pattern, text, re.IGNORECASE):
                return IntentResult(
                    domain=DOMAIN_MAP.get(action, IntentDomain.NOVEL),
                    action=action,
                    confidence=_rules.CONFIDENCE["strong_anchor"],
                    detail=text,
                    all_actions=[action],
                )
        return None

    def _detect_skill_by_name(self, text: str) -> Optional[str]:
        match = self._skill_pattern.search(text)
        return match.group(1).lower() if match else None

    async def _llm_classify(self, text: str, model_config: Dict) -> Optional[IntentResult]:
        from ..core.llm import acomplete

        system = (
            "你是一个小说写作助手的意图分类器。分析用户输入，判断需要执行哪些任务。\n\n"
            "规则：\n"
            "1. 如果用户只要求做一件事，返回单个意图\n"
            "2. 如果用户要求做多件事，按执行顺序返回多个意图\n"
            "3. 意图顺序很重要：先创建设定（世界观→角色→时间线→大纲），再写内容（章节→检查）\n\n"
            "如果请求超出现有类型，不要丢弃语义，返回一个简短英文 snake_case 自定义意图。"
            "只返回 JSON，不要任何其他文字。"
        )

        user = (
            "可用意图类型：\n"
            "- create_work: 创建新小说作品\n"
            "- generate_worldview: 生成世界观设定\n"
            "- update_canon: 更新 Canon OS / 隐藏世界观 / 隐藏设定 / 真相\n"
            "- generate_roles: 创建/生成新角色\n"
            "- modify_roles: 修改现有角色\n"
            "- generate_timeview: 生成时间观设定\n"
            "- generate_timeline: 生成时间线\n"
            "- generate_outline: 生成故事大纲\n"
            "- split_outline: 拆分大纲为章节\n"
            "- generate_plot: 生成剧情设计\n"
            "- write_chapter: 续写/写章节\n"
            "- delete_chapter: 删除指定章节并保留可恢复备份\n"
            "- rewrite_text: 改写/润色文本\n"
            "- summarize_chapter: 总结/概括章节\n"
            "- check_consistency: 检查设定一致性\n"
            "- expand_content: 扩写/丰富内容\n"
            "- generate_dialogue: 生成角色对话\n"
            "- generate_title: 生成标题\n"
            "- analyze_chapter: 分析章节\n"
            "- chat: 闲聊对话\n\n"
            f"用户输入：{text}\n\n"
            '返回 JSON：{"intents": ["意图类型1"], "detail": "用户原文", '
            '"confidence": 0.0, '
            '"target_assets": ["chapter/characters/outline/timeline/canon_os/public_worldview"]}\n'
            "confidence 是你对该判断的把握（0-1 之间的小数），不确定就给低值。\n"
            "只返回 JSON，不要其他内容。"
        )

        response = await acomplete(
            system=system, user=user,
            provider=model_config.get("provider", "openai_compatible"),
            api_key=model_config.get("api_key", ""),
            base_url=model_config.get("base_url", ""),
            model=model_config.get("model", "gpt-4o-mini"),
            temperature=0.1,
            proxy=model_config.get("proxy", ""),
        )

        json_str = self._extract_json(response)
        if not json_str:
            return None

        data = json.loads(json_str)
        intents = data.get("intents", [])
        if not isinstance(intents, list) or len(intents) == 0:
            single = data.get("intent") or data.get("Intent", "")
            if single:
                intents = [single]

        raw_intents = [str(item or "").strip().lower() for item in intents if str(item or "").strip()]
        if not raw_intents:
            return None

        normalized = [normalize_open_intent(item) for item in raw_intents]
        intents = list(dict.fromkeys(item for item in normalized if item))
        if not intents:
            return None

        # LLM 自评信心；字段缺失/非数/越界时回落默认值，保证忽略该字段的模型仍按原信心工作。
        # 显式排除 bool：float(True) == 1.0，否则 "confidence": true 会被当成满信心。
        # NaN/inf 由区间比较挡掉（两者与 0..1 的比较恒为 False）。
        confidence = _rules.CONFIDENCE["llm_classify"]
        raw_confidence = data.get("confidence")
        if not isinstance(raw_confidence, bool):
            try:
                parsed = float(raw_confidence)
            except (TypeError, ValueError):
                parsed = None
            if parsed is not None and 0.0 <= parsed <= 1.0:
                confidence = parsed

        primary = intents[0]
        domain = DOMAIN_MAP.get(primary, IntentDomain.CHAT)
        raw_primary = raw_intents[0]
        return IntentResult(
            domain=domain, action=primary,
            confidence=confidence, detail=text, all_actions=intents,
            raw_intent=raw_primary if primary == "creative_edit" else "",
            target_assets=[
                str(item) for item in data.get("target_assets", [])
                if isinstance(item, str)
            ],
            requires_planning=primary == "creative_edit",
        )

    def _regex_route(self, text: str) -> IntentResult:
        # 复合意图
        for pattern, intents in self.COMPOUND_PATTERNS:
            if re.search(pattern, text):
                action = intents[0]
                return IntentResult(
                    domain=DOMAIN_MAP.get(action, IntentDomain.NOVEL),
                    action=action, confidence=_rules.CONFIDENCE["compound"],
                    detail=text, all_actions=intents,
                )

        # 优先级: 修改 > 创建作品 > 写章节 > 其他创建 > 分析
        priority_order = _rules.build_priority_order()

        for action in priority_order:
            pattern = self.KEYWORD_PATTERNS.get(action, "")
            if pattern and re.search(pattern, text):
                domain = DOMAIN_MAP.get(action, IntentDomain.CHAT)
                return IntentResult(
                    domain=domain, action=action,
                    confidence=_rules.CONFIDENCE["keyword_regex"], detail=text, all_actions=[action],
                )

        return IntentResult(
            domain=IntentDomain.CHAT, action="chat",
            confidence=_rules.CONFIDENCE["chat_fallback"], detail=text, all_actions=["chat"],
        )

    @staticmethod
    def _extract_json(response: str) -> Optional[str]:
        json_match = re.search(r'```json\s*([\s\S]*?)\s*```', response)
        if json_match:
            return json_match.group(1)
        obj_match = re.search(r'\{[\s\S]*\}', response)
        return obj_match.group(0) if obj_match else None

    @staticmethod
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

    # ---- 向后兼容 ----

    def to_legacy_dict(self, result: IntentResult) -> Dict:
        """转换为旧 planner.py 格式 {intent, intents, detail}"""
        return {
            "intent": result.action,
            "intents": result.all_actions or [result.action],
            "detail": result.detail,
        }


# ============================================================
# Multi-intent ordering / conflict resolution
# (OPT-06: merged from the former intent_orchestrator.py)
# ============================================================

@dataclass
class IntentPlan:
    primary_intent: str
    ordered_intents: List[str] = field(default_factory=list)
    conflicts: List[Dict[str, Any]] = field(default_factory=list)
    resolution: str = ""


class IntentConflictResolver:

    INTENT_ORDER = _rules.build_intent_order()

    MUTUALLY_EXCLUSIVE: Dict[tuple, str] = _rules.MUTUALLY_EXCLUSIVE

    PREREQUISITES: Dict[str, List[str]] = _rules.build_prerequisites()

    def resolve(self, intents: List[str], project_state: Dict[str, Any]) -> IntentPlan:
        conflicts = self._detect_conflicts(intents)
        resolution = "; ".join(c.get("resolution", "") for c in conflicts) if conflicts else ""
        ordered = self._insert_prerequisites(intents, project_state)
        ordered = self._sort_by_dependency(ordered)
        primary = ordered[0] if ordered else intents[0]
        return IntentPlan(primary_intent=primary, ordered_intents=ordered,
                          conflicts=conflicts, resolution=resolution)

    def _detect_conflicts(self, intents: List[str]) -> List[Dict]:
        conflicts = []
        for (a, b), reason in self.MUTUALLY_EXCLUSIVE.items():
            if a in intents and b in intents:
                conflicts.append({"type": "mutual_exclusion", "intents": [a, b],
                                  "reason": reason, "resolution": f"保留 {a}，忽略 {b}"})
        return conflicts

    def _insert_prerequisites(self, intents: List[str], state: Dict[str, Any]) -> List[str]:
        result = list(intents)
        has_worldview = bool(state.get("worldview") or state.get("worldviewData"))
        has_roles = bool(state.get("roles") or state.get("characters") or state.get("charactersData"))
        has_outline = bool(state.get("outline") or state.get("outlineData"))
        for intent in intents:
            for prereq in self.PREREQUISITES.get(intent, []):
                if prereq in result:
                    continue
                if prereq == "generate_worldview" and not has_worldview:
                    result.insert(0, prereq)
                elif prereq == "generate_roles" and not has_roles:
                    result.insert(0, prereq)
                elif prereq == "generate_outline" and not has_outline:
                    result.insert(0, prereq)
        return result

    def _sort_by_dependency(self, intents: List[str]) -> List[str]:
        order_map = {name: i for i, name in enumerate(self.INTENT_ORDER)}
        return sorted(intents, key=lambda x: order_map.get(x, 999))
