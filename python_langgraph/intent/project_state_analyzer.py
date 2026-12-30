"""
ProjectStateAnalyzer — 根据项目状态修正用户意图

替代 ContextAwareRouter，提供通用 project_state → suggested_action 分析。
支持 LLM + 规则双路分析，输出 ProjectStateDecision。
"""

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("intent.project_state_analyzer")



@dataclass
class ProjectStateDecision:
    """项目状态分析结果"""
    suggested_action: str = ""
    confidence: float = 0.0
    rationale: str = ""
    missing_prerequisites: List[str] = field(default_factory=list)
    completed_items: List[str] = field(default_factory=list)


@dataclass
class ProjectState:
    """项目状态快照"""
    has_roles: bool = False
    has_worldview: bool = False
    has_outline: bool = False
    has_timeline: bool = False
    has_chapters: bool = False
    chapter_count: int = 0
    has_genre: bool = False
    current_genre: str = ""
    total_words: int = 0
    work_title: str = ""
    recent_operations: List[str] = field(default_factory=list)


class ProjectStateAnalyzer:
    """
    项目状态分析器

    职责：
    1. 根据项目当前状态修正用户意图
    2. 检测缺失的前置条件（如写章节前需要大纲）
    3. 建议下一步操作

    示例：
      用户: "继续"
      项目状态: 世界观完成, 角色完成, 大纲未生成
      → suggested_action: "generate_outline"（而非 "write_chapter"）
    """

    CREATION_ORDER = [
        "generate_worldview",
        "generate_roles",
        "generate_outline",
        "generate_timeline",
        "write_chapter",
    ]

    PREREQUISITES: Dict[str, List[str]] = {
        "write_chapter": ["has_worldview", "has_roles", "has_outline", "has_timeline"],
        "generate_outline": ["has_roles", "has_worldview"],
        "generate_roles": ["has_worldview"],
        "generate_timeline": ["has_outline"],
        "split_outline": ["has_outline"],
    }

    AMBIGUOUS_HINTS: Dict[str, Dict[str, str]] = {
        "继续": {
            "has_chapters": "write_chapter",
            "has_outline": "write_chapter",
            "has_roles": "generate_outline",
            "has_worldview": "generate_roles",
            "default": "generate_worldview",
        },
        "接着写": {
            "has_chapters": "write_chapter",
            "has_outline": "write_chapter",
            "has_roles": "generate_outline",
            "has_worldview": "generate_roles",
            "default": "generate_worldview",
        },
        "继续写": {
            "has_chapters": "write_chapter",
            "has_outline": "write_chapter",
            "has_roles": "generate_outline",
            "has_worldview": "generate_roles",
            "default": "generate_worldview",
        },
        "再来一章": {
            "has_chapters": "write_chapter",
            "has_outline": "write_chapter",
            "has_roles": "generate_outline",
            "has_worldview": "generate_roles",
            "default": "generate_worldview",
        },
        "下一章": {
            "has_outline": "write_chapter",
            "has_roles": "generate_outline",
            "has_worldview": "generate_roles",
            "default": "generate_worldview",
        },
        "写": {
            "has_chapters": "write_chapter",
            "has_outline": "write_chapter",
            "has_roles": "generate_outline",
            "has_worldview": "generate_roles",
            "default": "generate_worldview",
        },
    }

    def analyze(self, user_message: str, project_state: ProjectState) -> ProjectStateDecision:
        user_lower = user_message.strip().lower()

        for hint, rules in self.AMBIGUOUS_HINTS.items():
            if hint in user_message:
                return self._resolve_from_hints(rules, project_state, user_message)

        for action, prereqs in self.PREREQUISITES.items():
            if action in user_lower:
                missing = self._check_missing(prereqs, project_state)
                if missing:
                    return ProjectStateDecision(
                        suggested_action=missing[0],
                        confidence=0.85,
                        rationale=f"执行 '{action}' 前需要先完成: {', '.join(missing)}",
                        missing_prerequisites=missing,
                        completed_items=self._get_completed(project_state),
                    )

        next_step = self._find_next_creation_step(project_state)
        if next_step and self._is_vague_input(user_message):
            return ProjectStateDecision(
                suggested_action=next_step,
                confidence=0.7,
                rationale=f"根据项目状态，下一步建议: {next_step}",
                missing_prerequisites=self._get_missing_for(next_step, project_state),
                completed_items=self._get_completed(project_state),
            )

        return ProjectStateDecision(
            suggested_action="",
            confidence=0.0,
            rationale="无法从项目状态推断操作，使用原始意图路由",
            completed_items=self._get_completed(project_state),
        )

    async def analyze_with_llm(
        self,
        user_message: str,
        project_state: ProjectState,
        model_config: Optional[Dict] = None,
    ) -> ProjectStateDecision:
        rule_result = self.analyze(user_message, project_state)
        if rule_result.confidence >= 0.8:
            return rule_result
        if not model_config or not model_config.get("api_key"):
            return rule_result

        try:
            from ..core.llm import acomplete
            import re, json

            system = "你是一个小说创作项目状态分析器。根据项目当前状态和用户输入，建议下一步操作。只返回 JSON。"
            user = (
                f"用户输入: {user_message}\n"
                f"项目状态:\n"
                f"- 世界观: {'已完成' if project_state.has_worldview else '未完成'}\n"
                f"- 角色: {'已完成' if project_state.has_roles else '未完成'}\n"
                f"- 大纲: {'已完成' if project_state.has_outline else '未完成'}\n"
                f"- 时间线: {'已完成' if project_state.has_timeline else '未完成'}\n"
                f"- 章节数: {project_state.chapter_count}\n"
                f"- 体裁: {project_state.current_genre or '未知'}\n\n"
                f"可选操作: generate_worldview, generate_roles, generate_timeline, "
                f"generate_outline, split_outline, write_chapter, rewrite_text\n\n"
                f"返回 JSON: {{\"suggested_action\": \"操作名\", \"rationale\": \"推理\", "
                f"\"missing\": [\"缺失的前置条件\"]}}"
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

            obj = re.search(r'\{[\s\S]*\}', response)
            if obj:
                data = json.loads(obj.group(0))
                return ProjectStateDecision(
                    suggested_action=data.get("suggested_action", rule_result.suggested_action),
                    confidence=0.9,
                    rationale=data.get("rationale", rule_result.rationale),
                    missing_prerequisites=data.get("missing", rule_result.missing_prerequisites),
                    completed_items=rule_result.completed_items,
                )
        except Exception as e:
            _logger.error(f"LLM analysis failed: {e}")

        return rule_result

    def build_state(self, context: Dict[str, Any]) -> ProjectState:
        chapters = context.get("chapters") or context.get("recent_chapters") or []
        return ProjectState(
            has_roles=self._has_content(context.get("roles") or context.get("characters")),
            has_worldview=self._has_content(context.get("worldview") or context.get("worldviewData")),
            has_outline=self._has_outline_content(context.get("outline") or context.get("outlineData")),
            has_timeline=self._has_timeline_content(context.get("timeline") or context.get("timelineData")),
            has_chapters=len(chapters) > 0,
            chapter_count=len(chapters),
            has_genre=bool(context.get("novel_genre") or context.get("novelGenre")),
            current_genre=context.get("novel_genre", context.get("novelGenre", "")),
            total_words=context.get("total_words", 0),
            work_title=context.get("novel_title", context.get("novelTitle", "")),
            recent_operations=context.get("recent_operations", []),
        )

    def _resolve_from_hints(
        self, rules: Dict[str, str], state: ProjectState, user_message: str
    ) -> ProjectStateDecision:
        for condition in ["has_chapters", "has_outline", "has_roles", "has_worldview"]:
            if getattr(state, condition, False) and condition in rules:
                action = rules[condition]
                return ProjectStateDecision(
                    suggested_action=action,
                    confidence=0.85,
                    rationale=f"项目已有 {condition.replace('has_', '')}，建议: {action}",
                    completed_items=self._get_completed(state),
                )
        if "default" in rules:
            action = rules["default"]
            return ProjectStateDecision(
                suggested_action=action,
                confidence=0.7,
                rationale=f"项目处于初始状态，建议: {action}",
                missing_prerequisites=self._get_missing_for(action, state),
                completed_items=self._get_completed(state),
            )
        return ProjectStateDecision(suggested_action="", confidence=0.0)

    def _check_missing(self, prereqs: List[str], state: ProjectState) -> List[str]:
        mapping = {
            "has_worldview": "generate_worldview",
            "has_roles": "generate_roles",
            "has_outline": "generate_outline",
            "has_timeline": "generate_timeline",
        }
        missing = []
        for prereq in prereqs:
            if not getattr(state, prereq, False):
                missing.append(mapping.get(prereq, prereq))
        return missing

    def _get_completed(self, state: ProjectState) -> List[str]:
        completed = []
        if state.has_worldview:
            completed.append("worldview")
        if state.has_roles:
            completed.append("roles")
        if state.has_outline:
            completed.append("outline")
        if state.has_timeline:
            completed.append("timeline")
        if state.has_chapters:
            completed.append(f"chapters({state.chapter_count})")
        return completed

    def _get_missing_for(self, action: str, state: ProjectState) -> List[str]:
        prereqs = self.PREREQUISITES.get(action, [])
        return self._check_missing(prereqs, state)

    def _find_next_creation_step(self, state: ProjectState) -> Optional[str]:
        checks = {
            "generate_worldview": "has_worldview",
            "generate_roles": "has_roles",
            "generate_timeline": "has_timeline",
            "generate_outline": "has_outline",
        }
        for action, attr in checks.items():
            if not getattr(state, attr, False):
                return action
        if state.has_outline:
            return "write_chapter"
        return None

    def _is_vague_input(self, text: str) -> bool:
        vague_keywords = ["继续", "写", "开始", "下一步", "接着", "然后", "接下来", "go", "next"]
        text_lower = text.strip().lower()
        return any(kw in text_lower for kw in vague_keywords) and len(text.strip()) < 20

    def _has_content(self, value: Any) -> bool:
        value = self._decode_json_string(value)
        if value is None:
            return False
        if isinstance(value, str):
            return bool(value.strip())
        if isinstance(value, list):
            return any(self._has_content(item) for item in value)
        if isinstance(value, dict):
            return any(self._has_content(v) for v in value.values())
        return bool(value)

    def _has_outline_content(self, value: Any) -> bool:
        value = self._decode_json_string(value)
        if isinstance(value, dict):
            volumes = value.get("volumes")
            if isinstance(volumes, list):
                return any(
                    self._has_outline_content(vol) for vol in volumes
                    if isinstance(vol, dict)
                )
            # 解析失败的 raw 兜底也算「已有大纲」：资产已落盘，只是结构降级。
            # 判 False 会让 GoalRunner 在大纲实际存在时报「仍为空」中断链路。
            raw = value.get("raw")
            if isinstance(raw, str):
                return bool(raw.strip())
            items = value.get("items") or value.get("chapters") or []
            if isinstance(items, list):
                return len([item for item in items if self._has_content(item)]) > 0
            return self._has_content(items)
        return self._has_content(value)

    def _has_timeline_content(self, value: Any) -> bool:
        value = self._decode_json_string(value)
        if isinstance(value, dict):
            for key in ("plot_timeline", "items", "events", "public_history"):
                events = value.get(key)
                if self._has_content(events):
                    return True
            return any(self._has_timeline_content(v) for v in value.values())
        return self._has_content(value)

    @staticmethod
    def _decode_json_string(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        text = value.strip()
        if not text:
            return ""
        if text[0] not in "[{":
            return value
        try:
            return json.loads(text)
        except Exception as exc:
            _logger.debug(f"JSON string decode failed, returning raw value: {exc}")
            return value
