"""
ContextAwareRouter — 根据项目当前状态决定意图

「继续写」→ 有章节则 write_chapter，无角色则 generate_roles
"""

from dataclasses import dataclass
from typing import Dict, Optional, Any

from .intent_router import IntentRouter, IntentResult, IntentDomain, DOMAIN_MAP


@dataclass
class ContextProfile:
    has_roles: bool = False
    has_worldview: bool = False
    has_outline: bool = False
    has_timeline: bool = False
    has_chapters: bool = False
    chapter_count: int = 0
    current_genre: str = ""


class ContextAwareRouter:

    CONTEXT_HINTS = {
        "继续写": {"condition": "has_chapters", "override": "write_chapter", "fallback": "generate_roles"},
        "接着写": {"condition": "has_chapters", "override": "write_chapter", "fallback": "generate_roles"},
        "再来一章": {"condition": "has_chapters", "override": "write_chapter", "fallback": "generate_roles"},
        "下一章": {"condition": "has_outline", "override": "write_chapter", "fallback": "generate_outline"},
        "继续": {"condition": "has_chapters", "override": "write_chapter"},
        "创建角色": {"condition": "has_roles", "override": "modify_roles", "fallback": "generate_roles"},
    }

    def __init__(self, router: IntentRouter):
        self._router = router

    async def route(
        self, text: str, context: Optional[Dict] = None,
        model_config: Optional[Dict] = None,
    ) -> IntentResult:
        profile = self._build_profile(context or {})

        for hint, rule in self.CONTEXT_HINTS.items():
            if hint in text:
                condition = rule["condition"]
                if getattr(profile, condition, False):
                    return self._make_result(rule["override"], text)
                if "fallback" in rule:
                    return self._make_result(rule["fallback"], text)

        return await self._router.route(text, model_config)

    def _build_profile(self, context: Dict[str, Any]) -> ContextProfile:
        return ContextProfile(
            has_roles=bool(context.get("roles") or context.get("characters")),
            has_worldview=bool(context.get("worldview") or context.get("worldviewData")),
            has_outline=bool(context.get("outline") or context.get("outlineData")),
            has_timeline=bool(context.get("timeline") or context.get("timelineData")),
            has_chapters=bool(context.get("chapters") or context.get("recent_chapters")),
            chapter_count=len(context.get("chapters", []) or context.get("recent_chapters", [])),
            current_genre=context.get("novel_genre", context.get("novelGenre", "")),
        )

    def _make_result(self, action: str, text: str) -> IntentResult:
        domain = DOMAIN_MAP.get(action, IntentDomain.NOVEL)
        return IntentResult(domain=domain, action=action, confidence=0.85, detail=text, all_actions=[action])

