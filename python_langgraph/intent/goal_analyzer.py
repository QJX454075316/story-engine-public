"""
GoalAnalyzer — 理解用户真实目标

职责: 体裁判断、字数规模判断、题材识别、子任务推导
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("intent.goal_analyzer")



@dataclass
class GoalResult:
    primary_goal: str = ""
    goal_type: str = "write_chapters"
    genre_hint: str = ""
    estimated_volume: str = "medium"
    estimated_chapters: int = 0
    estimated_words: int = 0
    subtasks: List[str] = field(default_factory=list)
    priority_order: List[str] = field(default_factory=list)
    success_criteria: str = ""
    notes: str = ""


class GoalAnalyzer:

    GOAL_TASKS: Dict[str, List[str]] = {
        "create_world": ["generate_worldview", "generate_roles", "generate_outline"],
        "write_chapters": ["write_chapter"],
        "revise_content": ["rewrite_text"],
        "query_info": [],
    }

    VOLUME_KEYWORDS = {
        "short": ["短篇", "短", "几章", "一篇", "5000", "5千"],
        "medium": ["中篇", "连载", "10章", "20章"],
        "long": ["长篇", "大长篇", "百万", "100万", "完本"],
    }

    async def analyze(
        self, text: str, intent_result: Any,
        context: Optional[Dict[str, Any]] = None,
        model_config: Optional[Dict] = None,
        genre_result: Optional[Any] = None,       # v6.5: GenreRecognizer result
        project_state: Optional[Any] = None,       # v6.5: ProjectState from ProjectStateAnalyzer
    ) -> GoalResult:
        result = GoalResult()
        result.goal_type = self._derive_goal_type(intent_result)

        # v6.5: Use GenreResult from upstream if provided, else fall back to text extraction
        if genre_result and hasattr(genre_result, 'primary_genre'):
            pg = genre_result.primary_genre
            result.genre_hint = pg.value if hasattr(pg, 'value') else str(pg)
        else:
            result.genre_hint = self._extract_genre_hint(text)

        # v6.5: Use ProjectState for volume estimation
        if project_state and hasattr(project_state, 'chapter_count'):
            if project_state.chapter_count > 50:
                result.estimated_volume = "long"
        if not result.estimated_volume or result.estimated_volume == "medium":
            result.estimated_volume = self._estimate_volume(text)

        result.estimated_chapters, result.estimated_words = self._volume_to_numbers(result.estimated_volume)
        result.subtasks = self._derive_subtasks(intent_result, result)
        result.priority_order = list(result.subtasks)

        if model_config and model_config.get("api_key"):
            try:
                llm = await self._llm_analyze(text, intent_result, model_config)
                if llm:
                    if llm.genre_hint:
                        result.genre_hint = llm.genre_hint
                    if llm.estimated_volume != "medium":
                        result.estimated_volume = llm.estimated_volume
                        a, b = self._volume_to_numbers(result.estimated_volume)
                        result.estimated_chapters, result.estimated_words = a, b
                    if llm.subtasks:
                        result.subtasks = llm.subtasks
            except Exception as e:
                _logger.error(f"LLM failed: {e}")

        result.primary_goal = f"{result.goal_type}: {result.genre_hint or '未知'} ({result.estimated_volume})"
        return result

    def _derive_goal_type(self, intent_result: Any) -> str:
        action = getattr(intent_result, 'action', '') or str(intent_result)
        if action in ("create_work", "generate_worldview", "generate_roles", "generate_outline"):
            return "create_world"
        if action in ("rewrite_text", "modify_roles", "expand_content"):
            return "revise_content"
        if action in ("summarize_chapter", "analyze_chapter", "check_consistency"):
            return "query_info"
        return "write_chapters"

    def _extract_genre_hint(self, text: str) -> str:
        from ..genre_recognizer import GENRE_KEYWORDS
        for genre, keywords in GENRE_KEYWORDS.items():
            for kw in keywords:
                if kw in text:
                    return genre.value
        return ""

    def _estimate_volume(self, text: str) -> str:
        for vol, keywords in self.VOLUME_KEYWORDS.items():
            for kw in keywords:
                if kw in text:
                    return vol
        return "medium"

    def _volume_to_numbers(self, volume: str) -> tuple:
        if volume == "short":
            return 3, 5000
        elif volume == "long":
            return 100, 200000
        return 20, 50000

    def _derive_subtasks(self, intent_result: Any, goal: GoalResult) -> List[str]:
        default = self.GOAL_TASKS.get(goal.goal_type, [])
        actions = getattr(intent_result, 'all_actions', []) or []
        if len(actions) > 1:
            return list(actions)
        return default if default else [actions[0]] if actions else ["write_chapter"]

    async def _llm_analyze(self, text: str, intent_result: Any, model_config: Dict) -> Optional[GoalResult]:
        from ..core.llm import acomplete
        import re, json

        action = getattr(intent_result, 'action', 'write_chapter')
        system = "你是一个小说创作目标分析器。只返回 JSON。"
        user = (
            f"用户意图: {action}\n用户输入: {text}\n\n"
            f"返回 JSON: {{\"genre\": \"体裁\", \"volume\": \"short|medium|long\", \"subtasks\": [\"任务列表\"]}}"
        )

        response = await acomplete(
            system=system, user=user,
            provider=model_config.get("provider", "openai_compatible"),
            api_key=model_config.get("api_key", ""),
            base_url=model_config.get("base_url", ""),
            model=model_config.get("model", "gpt-4o-mini"),
            temperature=0.1, proxy=model_config.get("proxy", ""),
        )

        obj = re.search(r'\{[\s\S]*\}', response)
        if not obj:
            return None
        data = json.loads(obj.group(0))
        return GoalResult(
            genre_hint=data.get("genre", ""),
            estimated_volume=data.get("volume", "medium"),
            subtasks=data.get("subtasks", []),
        )
