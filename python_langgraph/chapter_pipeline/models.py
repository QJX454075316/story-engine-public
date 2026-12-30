"""Data objects passed between chapter pipeline stages."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, List, Optional


class CanonDebtExceeded(RuntimeError):
    """Raised when canon_failure_mode == 'strict' and canon debt exceeds the
    configured threshold, blocking chapter generation (OPT-04)."""


class PipelineQualityGateFailed(RuntimeError):
    """Raised when pipeline_failure_mode == 'strict' and a quality gate fails."""


# OPT-04: canon debt score above which strict mode blocks generation.
CANON_DEBT_BLOCK_THRESHOLD = 80


def enforce_canon_failure_mode(model_config: Dict[str, Any], canon_health: dict, phase: str, logger) -> None:
    """OPT-04: honor model_config['canon_failure_mode'] for a canon_health result.

    - "optional" (default): silent degrade, preserving legacy behavior.
    - "warn": log a warning when canon debt is elevated.
    - "strict": raise CanonDebtExceeded when debt exceeds the threshold,
      blocking generation so consistency failures cannot pass unnoticed.
    """
    mode = str((model_config or {}).get("canon_failure_mode", "optional")).lower()
    if mode == "optional":
        return
    health = (canon_health or {}).get("health") or {}
    debt_score = (health.get("debt") or {}).get("debt_score", 0) or 0
    if debt_score <= CANON_DEBT_BLOCK_THRESHOLD:
        return
    if mode == "strict":
        raise CanonDebtExceeded(
            f"Canon debt {debt_score}/100 超出阈值 {CANON_DEBT_BLOCK_THRESHOLD}，"
            f"章节生成已阻断（phase={phase}）。请先处理未解决的伏笔/悬念。"
        )
    if mode == "warn":
        logger.warning(f"[CANON] debt {debt_score}/100 偏高 (phase={phase})，请关注一致性")


def handle_pipeline_failure(
    ctx: Any,
    *,
    stage: str,
    code: str,
    exc: Exception,
    component: str,
    strict_key: str = "pipeline_failure_mode",
    strict_block: bool = False,
    details: Optional[Dict[str, Any]] = None,
    logger: Any = None,
) -> "PipelineIssue":
    """Record a structured issue and optionally block in strict mode."""
    mode = str(((getattr(ctx, "model_config", None) or {}).get(strict_key, "optional"))).lower()
    should_block = bool(strict_block and mode == "strict")
    issue_details = {
        "component": component,
        "error_type": type(exc).__name__,
    }
    issue_details.update(details or {})
    issue = ctx.add_issue(
        stage=stage,
        code=code,
        message=str(exc),
        severity="error" if should_block else "warning",
        details=issue_details,
    )
    if mode == "warn" and logger is not None:
        logger.warning(f"{component} failed: {exc}")
    if should_block:
        raise PipelineQualityGateFailed(f"{component} failed in strict mode: {exc}")
    return issue


def _text_len(value: Any) -> int:
    return len(value or "") if isinstance(value, str) else 0


@dataclass
class PipelineIssue:
    """Structured non-fatal or fatal issue observed during chapter pipeline execution."""

    stage: str
    code: str
    message: str
    severity: str = "warning"  # info, warning, error
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "code": self.code,
            "message": self.message,
            "severity": self.severity,
            "details": self.details,
        }


@dataclass
class PipelineStageMetric:
    """Timing and status for one chapter pipeline stage."""

    stage: str
    success: bool
    duration_ms: float
    error_type: str = ""
    error: str = ""
    resumed: bool = False
    usage_delta: Dict[str, Any] = field(default_factory=dict)
    budget_check: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "stage": self.stage,
            "success": self.success,
            "duration_ms": round(float(self.duration_ms or 0.0), 3),
        }
        if self.error_type:
            data["error_type"] = self.error_type
        if self.error:
            data["error"] = self.error
        if self.resumed:
            data["resumed"] = True
        if self.usage_delta:
            data["usage_delta"] = self.usage_delta
        if self.budget_check:
            data["budget_check"] = self.budget_check
        return data


@dataclass
class ChapterPreparationResult:
    chapter_id: int
    chapter_outline: str
    timeline_hint: str
    story_state: Any
    working_memory: str
    memory_context: str
    generation_mode: str = "balanced"
    generation_mode_score: Optional[int] = None
    generation_mode_reason: List[str] = field(default_factory=list)
    generation_mode_source: str = "fallback"
    budget: Dict[str, Any] = field(default_factory=dict)
    previous_results: Dict[str, Any] = field(default_factory=dict)
    plot_decision: Any = None
    character_decisions: Any = None

    def to_artifact(self) -> Dict[str, Any]:
        return {
            "chapter_id": self.chapter_id,
            "chapter_outline": self.chapter_outline,
            "timeline_hint": self.timeline_hint,
            "working_memory_chars": _text_len(self.working_memory),
            "memory_context_chars": _text_len(self.memory_context),
            "generation_mode": self.generation_mode,
            "generation_mode_score": self.generation_mode_score,
            "generation_mode_reason": self.generation_mode_reason,
            "generation_mode_source": self.generation_mode_source,
            "budget": self.budget,
            "previous_result_keys": list((self.previous_results or {}).keys()),
        }

    def to_resume_state(self) -> Dict[str, Any]:
        data = self.to_artifact()
        data.update({
            "working_memory": self.working_memory,
            "memory_context": self.memory_context,
        })
        return data

    @classmethod
    def from_resume_state(cls, data: Dict[str, Any]) -> "ChapterPreparationResult":
        data = data or {}
        return cls(
            chapter_id=int(data.get("chapter_id") or 1),
            chapter_outline=str(data.get("chapter_outline") or ""),
            timeline_hint=str(data.get("timeline_hint") or ""),
            story_state=None,
            working_memory=str(data.get("working_memory") or ""),
            memory_context=str(data.get("memory_context") or ""),
            generation_mode=str(data.get("generation_mode") or "balanced"),
            generation_mode_score=data.get("generation_mode_score"),
            generation_mode_reason=list(data.get("generation_mode_reason") or []),
            generation_mode_source=str(data.get("generation_mode_source") or "resume"),
            budget=dict(data.get("budget") or {}),
            previous_results={},
        )


@dataclass
class ChapterPlanningResult:
    character_states: Dict[str, Any] = field(default_factory=dict)
    relationships: Dict[str, Any] = field(default_factory=dict)
    behavior_constraints: str = ""
    selected_characters: List[Any] = field(default_factory=list)
    character_names: List[str] = field(default_factory=list)
    character_mind: str = ""
    arc_progress: Any = None
    arc_summary: str = ""
    health_warning: str = ""
    chapter_goal: str = ""
    story_graph: str = ""
    world_snapshot: str = ""
    volume_context: str = ""
    volume_blueprint_context: str = ""
    quest_context: str = ""
    canon_context: str = ""
    canon_writer_context: str = ""
    canon_planner_context: str = ""
    canon_plan: Dict[str, Any] = field(default_factory=dict)
    canon_bundle: Dict[str, Any] = field(default_factory=dict)
    canon_health: Dict[str, Any] = field(default_factory=dict)
    scenes: List[Any] = field(default_factory=list)
    scenes_dicts: Optional[List[dict]] = None
    directed_scenes: str = ""
    character_decisions: str = ""
    dialogue_plan: str = ""
    drama_guidance: str = ""
    planning_bundle: Dict[str, Any] = field(default_factory=dict)
    role_section: str = ""
    # 闸 3：规划期生成、尚未落盘的 major 角色。postprocess 拿到正文后判定
    # 是否真被采用；必须进 resume_state，否则续跑章节会丢掉这批角色。
    pending_majors: List[Dict[str, Any]] = field(default_factory=list)

    def to_artifact(self) -> Dict[str, Any]:
        return {
            "character_names": self.character_names,
            "character_count": len(self.character_names or []),
            "selected_character_count": len(self.selected_characters or []),
            "relationship_count": len(self.relationships or {}),
            "health_warning": self.health_warning,
            "chapter_goal_chars": _text_len(self.chapter_goal),
            "story_graph_chars": _text_len(self.story_graph),
            "world_snapshot_chars": _text_len(self.world_snapshot),
            "volume_context_chars": _text_len(self.volume_context),
            "canon_context_chars": _text_len(self.canon_context),
            "canon_writer_context_chars": _text_len(self.canon_writer_context),
            "canon_planner_context_chars": _text_len(self.canon_planner_context),
            "canon_plan": self.canon_plan,
            "canon_health": self.canon_health,
            "scene_count": len(self.scenes or []),
            "directed_scenes_chars": _text_len(self.directed_scenes),
            "dialogue_plan_chars": _text_len(self.dialogue_plan),
            "drama_guidance_chars": _text_len(self.drama_guidance),
            "planning_bundle": self.planning_bundle,
        }

    def to_resume_state(self) -> Dict[str, Any]:
        data = self.to_artifact()
        data.update({
            "character_states": self.character_states,
            "relationships": self.relationships,
            "behavior_constraints": self.behavior_constraints,
            "character_mind": self.character_mind,
            "arc_summary": self.arc_summary,
            "health_warning": self.health_warning,
            "chapter_goal": self.chapter_goal,
            "story_graph": self.story_graph,
            "world_snapshot": self.world_snapshot,
            "volume_context": self.volume_context,
            "volume_blueprint_context": self.volume_blueprint_context,
            "quest_context": self.quest_context,
            "canon_context": self.canon_context,
            "canon_writer_context": self.canon_writer_context,
            "canon_planner_context": self.canon_planner_context,
            "canon_bundle": self.canon_bundle,
            "scenes": self.scenes_dicts or [],
            "scenes_dicts": self.scenes_dicts or [],
            "directed_scenes": self.directed_scenes,
            "character_decisions": self.character_decisions,
            "dialogue_plan": self.dialogue_plan,
            "drama_guidance": self.drama_guidance,
            "role_section": self.role_section,
            "pending_majors": self.pending_majors,
        })
        return data

    @classmethod
    def from_resume_state(cls, data: Dict[str, Any]) -> "ChapterPlanningResult":
        data = data or {}
        scenes = list(data.get("scenes_dicts") or data.get("scenes") or [])
        return cls(
            character_states=dict(data.get("character_states") or {}),
            relationships=dict(data.get("relationships") or {}),
            behavior_constraints=str(data.get("behavior_constraints") or ""),
            selected_characters=[],
            character_names=list(data.get("character_names") or []),
            character_mind=str(data.get("character_mind") or ""),
            arc_progress=None,
            arc_summary=str(data.get("arc_summary") or ""),
            health_warning=str(data.get("health_warning") or ""),
            chapter_goal=str(data.get("chapter_goal") or ""),
            story_graph=str(data.get("story_graph") or ""),
            world_snapshot=str(data.get("world_snapshot") or ""),
            volume_context=str(data.get("volume_context") or ""),
            volume_blueprint_context=str(data.get("volume_blueprint_context") or ""),
            quest_context=str(data.get("quest_context") or ""),
            canon_context=str(data.get("canon_context") or ""),
            canon_writer_context=str(data.get("canon_writer_context") or ""),
            canon_planner_context=str(data.get("canon_planner_context") or ""),
            canon_plan=dict(data.get("canon_plan") or {}),
            canon_bundle=dict(data.get("canon_bundle") or {}),
            canon_health=dict(data.get("canon_health") or {}),
            scenes=scenes,
            scenes_dicts=scenes,
            directed_scenes=str(data.get("directed_scenes") or ""),
            character_decisions=str(data.get("character_decisions") or ""),
            dialogue_plan=str(data.get("dialogue_plan") or ""),
            drama_guidance=str(data.get("drama_guidance") or ""),
            planning_bundle=dict(data.get("planning_bundle") or {}),
            role_section=str(data.get("role_section") or ""),
            pending_majors=list(data.get("pending_majors") or []),
        )


@dataclass
class ChapterContextResult:
    optimized_context: Any
    user_request: str = ""

    def to_artifact(self) -> Dict[str, Any]:
        optimized = self.optimized_context
        return {
            "optimized_context_type": type(optimized).__name__,
            "user_request_chars": _text_len(self.user_request),
            "token_budget": getattr(optimized, "budget", getattr(optimized, "token_budget", None)),
            "estimated_tokens": getattr(
                optimized,
                "total_estimated_tokens",
                getattr(optimized, "estimated_tokens", None),
            ),
        }

    def to_resume_state(self) -> Dict[str, Any]:
        optimized = self.optimized_context
        prompt = ""
        if hasattr(optimized, "to_prompt_string"):
            prompt = optimized.to_prompt_string()
        elif hasattr(optimized, "to_prompt"):
            prompt = optimized.to_prompt()
        else:
            prompt = str(optimized or "")
        data = self.to_artifact()
        data.update({
            "prompt": prompt,
            "user_request": self.user_request,
            "legacy_fields": {
                "work_id": getattr(optimized, "work_id", ""),
                "novel_title": getattr(optimized, "novel_title", ""),
                "novel_genre": getattr(optimized, "novel_genre", ""),
                "current_chapter_title": getattr(optimized, "current_chapter_title", ""),
                "behavior_constraints": getattr(optimized, "behavior_constraints", ""),
                "tension_target": getattr(optimized, "tension_target", 50),
            },
        })
        return data

    @classmethod
    def from_resume_state(cls, data: Dict[str, Any]) -> "ChapterContextResult":
        data = data or {}
        prompt = str(data.get("prompt") or "")
        legacy = dict(data.get("legacy_fields") or {})
        try:
            from ..memory.narrative_context_engine import ContextSection, OptimizedContext
            optimized = OptimizedContext(
                sections=[ContextSection("resume_prompt", prompt, priority=0, estimated_tokens=len(prompt) // 2)],
                total_estimated_tokens=int(data.get("estimated_tokens") or max(len(prompt) // 2, 0)),
                budget=int(data.get("token_budget") or 0),
                compression_ratio=1.0,
                **legacy,
            )
        except Exception:
            optimized = SimpleNamespace(
                **legacy,
                to_prompt=lambda: prompt,
                to_prompt_string=lambda: prompt,
            )
        return cls(
            optimized_context=optimized,
            user_request=str(data.get("user_request") or ""),
        )


@dataclass
class ChapterWritingResult:
    chapter_output: Any
    genre_plugin: Any = None
    genre_guidelines: str = ""
    style_profile: Any = None

    def to_artifact(self) -> Dict[str, Any]:
        output = self.chapter_output
        return {
            "title": getattr(output, "title", ""),
            "content_chars": _text_len(getattr(output, "content", "")),
            "summary": getattr(output, "summary", ""),
            "word_count": getattr(output, "word_count", 0),
            "tension_change": getattr(output, "tension_change", 0),
            "genre_guidelines_chars": _text_len(self.genre_guidelines),
            "genre_plugin": getattr(self.genre_plugin, "genre_name", None),
            "style_profile": getattr(self.style_profile, "name", None),
        }

    def to_resume_state(self) -> Dict[str, Any]:
        output = self.chapter_output
        data = self.to_artifact()
        data.update({
            "chapter_output": {
                "title": getattr(output, "title", ""),
                "content": getattr(output, "content", ""),
                "summary": getattr(output, "summary", ""),
                "word_count": getattr(output, "word_count", 0),
                "tension_change": getattr(output, "tension_change", 0),
                "characters_involved": list(getattr(output, "characters_involved", []) or []),
            },
            "genre_guidelines": self.genre_guidelines,
        })
        return data

    @classmethod
    def from_resume_state(cls, data: Dict[str, Any]) -> "ChapterWritingResult":
        data = data or {}
        output = dict(data.get("chapter_output") or {})
        chapter_output = SimpleNamespace(
            title=str(output.get("title") or data.get("title") or ""),
            content=str(output.get("content") or ""),
            summary=str(output.get("summary") or data.get("summary") or ""),
            word_count=int(output.get("word_count") or data.get("word_count") or len(str(output.get("content") or ""))),
            tension_change=int(output.get("tension_change") or data.get("tension_change") or 0),
            characters_involved=list(output.get("characters_involved") or []),
        )
        return cls(
            chapter_output=chapter_output,
            genre_plugin=None,
            genre_guidelines=str(data.get("genre_guidelines") or ""),
            style_profile=None,
        )


@dataclass
class ChapterPostProcessResult:
    success: bool = True
    events: List[Any] = field(default_factory=list)
    update_result: Any = None
    output: Dict[str, Any] = field(default_factory=dict)
    steps: List[Dict[str, Any]] = field(default_factory=list)

    def to_artifact(self) -> Dict[str, Any]:
        chapter_quality = (self.output or {}).get("chapter_quality") or {}
        return {
            "success": self.success,
            "event_count": len(self.events or []),
            "output_keys": list((self.output or {}).keys()),
            "word_count": (self.output or {}).get("word_count", 0),
            "content_chars": _text_len((self.output or {}).get("content", "")),
            "chapter_quality": chapter_quality,
            "quality_score": chapter_quality.get("score"),
            "quality_grade": chapter_quality.get("grade"),
            "review_required": bool(chapter_quality.get("review_required")),
            "steps": self.steps,
        }

    def to_resume_state(self) -> Dict[str, Any]:
        return self.to_artifact()


@dataclass
class ChapterPipelineContext:
    work_id: str
    user_message: str
    model_config: Dict[str, Any]
    raw_context: Dict[str, Any]
    previous_results: Dict[str, Any] = field(default_factory=dict)
    preparation: Optional[ChapterPreparationResult] = None
    planning: Optional[ChapterPlanningResult] = None
    context_result: Optional[ChapterContextResult] = None
    writing: Optional[ChapterWritingResult] = None
    postprocess: Optional[ChapterPostProcessResult] = None
    artifacts: Dict[str, Any] = field(default_factory=dict)
    pending_engine_artifacts: List[Dict[str, Any]] = field(default_factory=list)
    genre: str = ""
    genre_context: str = ""
    genre_guidelines: str = ""
    genre_plugin: Any = None
    generation_mode: str = "balanced"
    generation_mode_config: Dict[str, Any] = field(default_factory=dict)
    generation_mode_reason: List[str] = field(default_factory=list)
    generation_mode_score: Optional[int] = None
    generation_mode_source: str = "fallback"
    budget: Dict[str, Any] = field(default_factory=dict)
    issues: List[PipelineIssue] = field(default_factory=list)
    stage_metrics: List[PipelineStageMetric] = field(default_factory=list)
    resume_from_checkpoint: bool = False
    resume_checkpoint_path: str = ""
    resume_state: Dict[str, Any] = field(default_factory=dict)
    resume_completed_stages: List[str] = field(default_factory=list)

    def record_artifact(self, name: str, data: Dict[str, Any]) -> None:
        self.artifacts[name] = data or {}

    def record_resume_state(self, stage: str, result: Any) -> None:
        if hasattr(result, "to_resume_state"):
            self.resume_state[stage] = result.to_resume_state()
        elif hasattr(result, "to_artifact"):
            self.resume_state[stage] = result.to_artifact()
        else:
            self.resume_state[stage] = {}

    def add_issue(
        self,
        stage: str,
        code: str,
        message: str,
        severity: str = "warning",
        details: Optional[Dict[str, Any]] = None,
    ) -> PipelineIssue:
        issue = PipelineIssue(
            stage=stage,
            code=code,
            message=message,
            severity=severity,
            details=details or {},
        )
        self.issues.append(issue)
        return issue

    def issues_to_artifact(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {}
        for issue in self.issues:
            counts[issue.severity] = counts.get(issue.severity, 0) + 1
        return {
            "issue_count": len(self.issues),
            "by_severity": counts,
            "issues": [issue.to_dict() for issue in self.issues],
        }

    def add_stage_metric(
        self,
        stage: str,
        success: bool,
        duration_ms: float,
        error_type: str = "",
        error: str = "",
        resumed: bool = False,
        usage_delta: Optional[Dict[str, Any]] = None,
        budget_check: Optional[Dict[str, Any]] = None,
    ) -> PipelineStageMetric:
        metric = PipelineStageMetric(
            stage=stage,
            success=success,
            duration_ms=duration_ms,
            error_type=error_type,
            error=error,
            resumed=resumed,
            usage_delta=usage_delta or {},
            budget_check=budget_check or {},
        )
        self.stage_metrics.append(metric)
        return metric

    def metrics_to_artifact(self) -> Dict[str, Any]:
        stages = [metric.to_dict() for metric in self.stage_metrics]
        total = sum(float(metric.get("duration_ms", 0.0) or 0.0) for metric in stages)
        slowest = max(stages, key=lambda item: item.get("duration_ms", 0.0), default={})
        usage_total = self._usage_total(stages)
        artifact = {
            "stage_count": len(stages),
            "success_count": sum(1 for item in stages if item.get("success")),
            "failure_count": sum(1 for item in stages if not item.get("success")),
            "budget_warn_count": sum(1 for item in stages if (item.get("budget_check") or {}).get("status") == "warn"),
            "budget_blocked_count": sum(1 for item in stages if (item.get("budget_check") or {}).get("status") == "blocked"),
            "total_duration_ms": round(total, 3),
            "slowest_stage": slowest.get("stage", ""),
            "slowest_duration_ms": slowest.get("duration_ms", 0.0),
            "stages": stages,
        }
        if usage_total:
            artifact["usage_total"] = usage_total
        return artifact

    @staticmethod
    def _usage_total(stages: list) -> Dict[str, int]:
        """全章 LLM 用量总账：各阶段 usage_delta 求和（含缓存命中 tokens）。"""
        fields = (
            "call_count", "input_tokens", "cached_input_tokens",
            "output_tokens", "total_tokens", "total_retries",
        )
        result: Dict[str, int] = {key: 0 for key in fields}
        has_usage = False
        for stage in stages:
            delta = stage.get("usage_delta") or {}
            for key in fields:
                value = int(delta.get(key) or 0)
                result[key] += value
                if value:
                    has_usage = True
        # 缓存命中率 = cached / input（对齐 .novel/usage.json 的计数口径）
        if result["input_tokens"] > 0 and result["cached_input_tokens"] > 0:
            result["cache_hit_rate"] = round(
                result["cached_input_tokens"] / result["input_tokens"], 4
            )
        return result if has_usage else {}

    def summary_to_artifact(
        self,
        success: bool = True,
        include_self: bool = False,
    ) -> Dict[str, Any]:
        metrics = self.metrics_to_artifact()
        issues = self.issues_to_artifact()
        chapter_id = self.preparation.chapter_id if self.preparation is not None else None
        artifact_names = list(self.artifacts.keys())
        if include_self and "pipeline_summary" not in artifact_names:
            artifact_names.append("pipeline_summary")
        return {
            "success": bool(success),
            "chapter_id": chapter_id,
            "generation_mode": self.generation_mode,
            "generation_mode_source": self.generation_mode_source,
            "generation_mode_score": self.generation_mode_score,
            "generation_mode_reason": self.generation_mode_reason,
            "budget": self.budget,
            "stage_count": metrics.get("stage_count", 0),
            "budget_warn_count": metrics.get("budget_warn_count", 0),
            "budget_blocked_count": metrics.get("budget_blocked_count", 0),
            "total_duration_ms": metrics.get("total_duration_ms", 0.0),
            "slowest_stage": metrics.get("slowest_stage", ""),
            "slowest_duration_ms": metrics.get("slowest_duration_ms", 0.0),
            "issue_count": issues.get("issue_count", 0),
            "issues_by_severity": issues.get("by_severity", {}),
            "artifact_count": len(artifact_names),
            "artifacts": artifact_names,
        }
