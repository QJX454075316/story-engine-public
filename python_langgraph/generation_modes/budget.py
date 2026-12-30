"""Token budget control for long-form generation."""

from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Optional


MODE_ESTIMATED_TOKENS = {
    "fast": 6000,
    "fast_scene": 18000,
    "balanced": 12000,
    "premium": 30000,
    "premium_v2": 30000,
    "premium_legacy": 42000,
}


@dataclass
class BudgetDecision:
    requested_mode: str
    selected_mode: str
    estimated_tokens: int
    total_budget: Optional[int] = None
    used_tokens: int = 0
    remaining_tokens: Optional[int] = None
    chapter_index: int = 1
    target_chapters: int = 0
    per_remaining_chapter_budget: Optional[int] = None
    pressure: str = "none"
    reasons: List[str] = field(default_factory=list)
    budget_enabled: bool = False
    stage_policy: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "requested_mode": self.requested_mode,
            "selected_mode": self.selected_mode,
            "estimated_tokens": self.estimated_tokens,
            "total_budget": self.total_budget,
            "used_tokens": self.used_tokens,
            "remaining_tokens": self.remaining_tokens,
            "chapter_index": self.chapter_index,
            "target_chapters": self.target_chapters,
            "per_remaining_chapter_budget": self.per_remaining_chapter_budget,
            "pressure": self.pressure,
            "reasons": self.reasons,
            "budget_enabled": self.budget_enabled,
            "stage_policy": self.stage_policy,
        }


class BudgetController:
    """Constrain generation mode based on a novel-wide token budget."""

    def __init__(self, model_config: Dict[str, Any]):
        self.config = model_config or {}

    def decide(self, requested_mode: str, context: Dict[str, Any], source: str = "auto") -> BudgetDecision:
        budget = self._budget_config()
        requested_mode = requested_mode or "balanced"
        if not budget:
            return BudgetDecision(
                requested_mode=requested_mode,
                selected_mode=requested_mode,
                estimated_tokens=self.estimate_mode_tokens(requested_mode),
                budget_enabled=False,
                reasons=["未启用 novel_budget"],
            )

        total = self._safe_int(budget.get("total_token_budget"))
        used = max(
            self._safe_int(budget.get("used_tokens")),
            self._safe_int(self.config.get("used_tokens")),
            self._safe_int((context or {}).get("used_tokens")),
            self._safe_int((context or {}).get("estimated_used_tokens")),
        )
        target_chapters = self._safe_int(budget.get("target_chapters"))
        chapter_index = self._safe_int((context or {}).get("chapter_id")) or 1
        remaining = max(total - used, 0) if total else None
        chapters_left = None
        per_chapter = None
        if target_chapters:
            chapters_left = max(target_chapters - chapter_index + 1, 1)
            if remaining is not None:
                per_chapter = remaining // chapters_left

        pressure = self._pressure(remaining, total, per_chapter)
        selected = requested_mode
        reasons = [f"预算压力：{pressure}"]

        if source == "auto":
            max_mode = self._max_mode_for_pressure(pressure, per_chapter)
            selected = self._cap_mode(requested_mode, max_mode)
            if selected != requested_mode:
                reasons.append(f"预算限制：{requested_mode}降级为{selected}")
        else:
            est = self.estimate_mode_tokens(requested_mode)
            if remaining is not None and est > remaining:
                reasons.append(f"显式模式预计{est} tokens，超过剩余预算{remaining}")
            elif per_chapter is not None and est > per_chapter * 1.5:
                reasons.append(f"显式模式预计{est} tokens，高于单章均摊预算{per_chapter}")

        return BudgetDecision(
            requested_mode=requested_mode,
            selected_mode=selected,
            estimated_tokens=self.estimate_mode_tokens(selected),
            total_budget=total,
            used_tokens=used,
            remaining_tokens=remaining,
            chapter_index=chapter_index,
            target_chapters=target_chapters,
            per_remaining_chapter_budget=per_chapter,
            pressure=pressure,
            reasons=reasons,
            budget_enabled=True,
            stage_policy=self.stage_policy(pressure),
        )

    def apply_stage_policy(self, mode_config: Dict[str, Any], decision: BudgetDecision) -> Dict[str, Any]:
        config = dict(mode_config or {})
        policy = decision.stage_policy or {}
        for feature in policy.get("disable_features", []):
            config[feature] = False
        for key, value in (policy.get("force_values") or {}).items():
            config[key] = value
        config["budget_stage_policy"] = policy
        return config

    def estimate_mode_tokens(self, mode: str) -> int:
        budget = self._budget_config() or {}
        override = budget.get("mode_token_estimates") or self.config.get("mode_token_estimates") or {}
        if isinstance(override, dict) and mode in override:
            return self._safe_int(override[mode]) or MODE_ESTIMATED_TOKENS.get(mode, 12000)
        return MODE_ESTIMATED_TOKENS.get(mode, 12000)

    def _budget_config(self) -> Dict[str, Any]:
        budget = self.config.get("novel_budget") or self.config.get("budget") or {}
        return budget if isinstance(budget, dict) and budget.get("total_token_budget") else {}

    @staticmethod
    def stage_policy(pressure: str) -> Dict[str, Any]:
        """Return feature-level cost controls for current budget pressure."""
        if pressure == "critical":
            return {
                "level": "critical",
                "disable_features": [
                    "planning_bundle",
                    "postprocess_bundle",
                    "narrative_simulation",
                    "dialogue_plan",
                    "scene_director",
                    "fact_extraction",
                ],
                "force_values": {
                    "writer_refinement": False,
                    "critic_eval": "rule",
                    "event_extraction": False,
                },
            }
        if pressure == "high":
            return {
                "level": "high",
                "disable_features": [
                    "planning_bundle",
                    "postprocess_bundle",
                    "narrative_simulation",
                    "fact_extraction",
                ],
                "force_values": {
                    "writer_refinement": "on_low_score",
                    "critic_eval": "rule",
                },
            }
        if pressure == "medium":
            return {
                "level": "medium",
                "disable_features": [],
                "force_values": {
                    "critic_eval": "rule",
                },
            }
        return {"level": pressure or "none", "disable_features": [], "force_values": {}}

    @staticmethod
    def _pressure(remaining: Optional[int], total: int, per_chapter: Optional[int]) -> str:
        if not total or remaining is None:
            return "none"
        ratio = remaining / max(total, 1)
        if remaining <= 0 or (per_chapter is not None and per_chapter < 7000):
            return "critical"
        if ratio < 0.12 or (per_chapter is not None and per_chapter < 10000):
            return "high"
        if ratio < 0.25 or (per_chapter is not None and per_chapter < 16000):
            return "medium"
        return "low"

    @staticmethod
    def _max_mode_for_pressure(pressure: str, per_chapter: Optional[int]) -> str:
        if pressure == "critical":
            return "fast"
        if pressure == "high":
            return "balanced"
        if pressure == "medium" and per_chapter is not None and per_chapter < 18000:
            return "balanced"
        return "premium"

    @staticmethod
    def _cap_mode(mode: str, max_mode: str) -> str:
        rank = {"fast": 0, "fast_scene": 1, "balanced": 1, "premium": 2, "premium_v2": 2, "premium_legacy": 3}
        normalized = "premium" if mode in {"premium_v2", "premium_legacy"} else mode
        if rank.get(normalized, 1) <= rank.get(max_mode, 1):
            return mode
        return max_mode

    @staticmethod
    def _safe_int(value: Any) -> int:
        try:
            if value in (None, ""):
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


class StageBudgetGuard:
    """Evaluate per-stage token budgets without owning token accounting."""

    def __init__(self, model_config: Dict[str, Any]):
        self.config = model_config or {}

    def check(self, stage: str, spent_tokens: int) -> Dict[str, Any]:
        limits = self._stage_limits()
        limit = None
        for key in self._stage_keys(stage):
            if key in limits:
                limit = limits.get(key)
                break
        soft, hard = self._soft_hard(limit)
        spent = BudgetController._safe_int(spent_tokens)
        status = "ok"
        if hard and spent > hard:
            status = "blocked"
        elif soft and spent > soft:
            status = "warn"
        return {
            "stage": stage,
            "spent_tokens": spent,
            "soft_limit": soft,
            "hard_limit": hard,
            "status": status,
            "should_skip_expensive_steps": status in {"warn", "blocked"},
            "should_block": status == "blocked",
        }

    def _stage_limits(self) -> Dict[str, Any]:
        budget = self.config.get("novel_budget") or self.config.get("budget") or {}
        limits = budget.get("stage_limits") or self.config.get("stage_limits") or {}
        return limits if isinstance(limits, dict) else {}

    @staticmethod
    def _stage_keys(stage: str) -> list[str]:
        raw = str(stage or "")
        stripped = raw.replace("chapter_", "", 1)
        aliases = {
            "writing": ["writing", "writer"],
            "writer": ["writer", "writing"],
            "planning": ["planning", "planner"],
            "planner": ["planner", "planning"],
            "postprocess": ["postprocess", "post_process", "post"],
            "post_process": ["post_process", "postprocess", "post"],
            "context": ["context", "context_os"],
            "preparation": ["preparation", "prepare"],
        }
        keys = [raw]
        for item in [stripped, *aliases.get(stripped, [])]:
            if item and item not in keys:
                keys.append(item)
        return keys

    @staticmethod
    def _soft_hard(limit: Any) -> tuple[int, int]:
        if isinstance(limit, dict):
            soft = BudgetController._safe_int(limit.get("soft") or limit.get("soft_limit"))
            hard = BudgetController._safe_int(limit.get("hard") or limit.get("hard_limit"))
            return soft, hard or soft
        hard = BudgetController._safe_int(limit)
        return 0, hard


class StageModelRouter:
    """Pick a model profile for a stage based on risk and budget pressure."""

    def __init__(self, model_config: Dict[str, Any]):
        self.config = model_config or {}

    def route(
        self,
        stage: str,
        risk_score: int = 0,
        budget_pressure: str = "none",
        cache_hit_rate: float | None = None,
    ) -> Dict[str, Any]:
        profile = self._profile(stage)
        model = profile.get("model") or self.config.get("model", "")
        reason = "stage_default" if model else "global_default"
        if budget_pressure in {"high", "critical"} and (profile.get("cheap_model") or self.config.get("cheap_model")):
            model = profile.get("cheap_model") or self.config.get("cheap_model")
            reason = "budget_pressure"
        elif cache_hit_rate is not None and cache_hit_rate < 0.15 and profile.get("cheap_model"):
            model = profile.get("cheap_model")
            reason = "low_cache_hit"
        elif int(risk_score or 0) >= 8 and profile.get("strong_model"):
            model = profile.get("strong_model")
            reason = "high_risk"
        routed = dict(profile)
        routed["model"] = model
        routed["stage"] = stage
        routed["reason"] = reason
        routed["budget_pressure"] = budget_pressure
        routed["risk_score"] = int(risk_score or 0)
        return routed

    def _profile(self, stage: str) -> Dict[str, Any]:
        profiles = self.config.get("stage_model_profile") or self.config.get("model_profile") or {}
        if not isinstance(profiles, dict):
            return {}
        profile = profiles.get(stage) or profiles.get(str(stage).replace("chapter_", "")) or {}
        return dict(profile) if isinstance(profile, dict) else {}
