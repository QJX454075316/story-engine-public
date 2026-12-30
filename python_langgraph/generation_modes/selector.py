"""Automatic chapter generation mode selection."""

import re
from typing import Any, Dict, List

from .budget import BudgetController
from .modes import DEFAULT_GENERATION_MODE, GENERATION_MODES, get_generation_mode


class ChapterModeSelector:
    """Score chapter importance and select fast/balanced/premium."""

    PREMIUM_KEYWORDS = [
        "真相", "揭露", "反转", "背叛", "死亡", "决战",
        "告白", "分手", "觉醒", "突破", "牺牲", "崩溃",
        "正面冲突", "第一次", "最终", "高潮",
    ]
    BALANCED_KEYWORDS = [
        "冲突", "调查", "追踪", "试探", "合作",
        "危机", "伏笔", "线索", "误会",
    ]

    def select(self, context: Dict[str, Any]) -> Dict[str, Any]:
        score = 0
        reasons: List[str] = []

        chapter_id = self._safe_int(context.get("chapter_id"))
        title = str(context.get("chapter_title", "") or "")
        outline = str(context.get("chapter_outline", "") or "")
        key_events = context.get("chapter_key_events", "")
        text = f"{title}\n{outline}\n{key_events}"

        if chapter_id == 1:
            score += 6
            reasons.append("第一章")

        if context.get("is_volume_start") or context.get("is_volume_end"):
            score += 3
            reasons.append("卷首/卷尾")

        if context.get("arc_stage") in {"climax", "turning_point", "resolution"}:
            score += 4
            reasons.append("关键剧情阶段")

        premium_hits = [k for k in self.PREMIUM_KEYWORDS if k in text]
        balanced_hits = [k for k in self.BALANCED_KEYWORDS if k in text]
        score += len(premium_hits) * 2
        score += len(balanced_hits)

        if premium_hits:
            reasons.append(f"高重要性关键词：{', '.join(premium_hits[:5])}")
        if balanced_hits:
            reasons.append(f"中重要性关键词：{', '.join(balanced_hits[:5])}")

        if context.get("new_characters"):
            score += 2
            reasons.append("新角色登场")

        if self._safe_int(context.get("reveal_count")) >= 1:
            score += 2
            reasons.append("存在信息揭露")

        if self._safe_float(context.get("conflict_score")) >= 0.7:
            score += 2
            reasons.append("冲突强度高")

        if score >= 6:
            mode = "premium"
        elif score <= 1:
            mode = "fast"
        else:
            mode = "balanced"

        return {
            "mode": mode,
            "score": score,
            "reasons": reasons or ["默认均衡策略"],
            "source": "auto",
        }

    def _safe_int(self, value: Any) -> int:
        try:
            if value is None or value == "":
                return 0
            if isinstance(value, (int, float)):
                return int(value)
            text = str(value).strip()
            if text.isdigit():
                return int(text)
            match = re.search(r"\d+", text)
            if match:
                return int(match.group(0))
            return 0
        except (TypeError, ValueError):
            return 0

    def _safe_float(self, value: Any) -> float:
        try:
            if value is None or value == "":
                return 0.0
            return float(value)
        except (TypeError, ValueError):
            return 0.0


def resolve_generation_mode(context: Dict[str, Any], model_config: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve explicit/model/auto generation mode into config plus explanation."""
    context = context or {}
    model_config = model_config or {}
    requested = (
        context.get("generation_mode")
        or model_config.get("generation_mode")
        or "auto"
    )
    requested = str(requested or "auto").strip().lower()

    if requested in GENERATION_MODES:
        controller = BudgetController(model_config)
        budget_decision = controller.decide(
            requested, context, source="explicit"
        )
        return {
            "mode": requested,
            "config": controller.apply_stage_policy(get_generation_mode(requested), budget_decision),
            "score": None,
            "reasons": [f"显式指定：{requested}", *budget_decision.reasons],
            "source": "explicit",
            "budget": budget_decision.to_dict(),
        }

    if requested and requested != "auto":
        controller = BudgetController(model_config)
        decision = controller.decide(
            DEFAULT_GENERATION_MODE, context, source="fallback"
        )
        return {
            "mode": DEFAULT_GENERATION_MODE,
            "config": controller.apply_stage_policy(get_generation_mode(DEFAULT_GENERATION_MODE), decision),
            "score": None,
            "reasons": [f"未知模式 {requested}，使用 {DEFAULT_GENERATION_MODE}"],
            "source": "fallback",
            "budget": decision.to_dict(),
        }

    selection = ChapterModeSelector().select(context)
    requested_mode = selection["mode"]
    controller = BudgetController(model_config)
    budget_decision = controller.decide(
        requested_mode, context, source="auto"
    )
    mode = budget_decision.selected_mode
    return {
        "mode": mode,
        "config": controller.apply_stage_policy(get_generation_mode(mode), budget_decision),
        "score": selection["score"],
        "reasons": [*selection["reasons"], *budget_decision.reasons],
        "source": selection["source"],
        "budget": budget_decision.to_dict(),
    }
