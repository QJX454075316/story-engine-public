"""Chapter pipeline executor."""

from pathlib import Path
from datetime import datetime
import asyncio
import re
import time
import traceback

from ..cli.usage_tracker import usage_delta
from ..core.llm import get_token_usage_totals
from ..core.logger import get_logger as _get_logger
from ..generation_modes.budget import StageBudgetGuard
from .context import ChapterContextPipeline
from .models import (
    ChapterContextResult,
    ChapterPipelineContext,
    ChapterPlanningResult,
    ChapterPreparationResult,
    ChapterWritingResult,
)
from .planning import ChapterPlanningPipeline
from .postprocess import ChapterPostProcessPipeline
from .preparation import ChapterPreparationPipeline
from .writing import ChapterWritingPipeline

_logger = _get_logger("chapter_pipeline.executor")


class ChapterPipelineExecutor:
    """Coordinates all chapter-writing pipeline stages."""

    STAGE_ATTRS = {
        "chapter_preparation": "preparation",
        "chapter_planning": "planning",
        "chapter_context": "context_result",
        "chapter_writing": "writing",
        "chapter_postprocess": "postprocess",
    }

    def __init__(self, orchestrator):
        self.orch = orchestrator
        self.preparation = ChapterPreparationPipeline(orchestrator)
        self.planning = ChapterPlanningPipeline(orchestrator)
        self.context = ChapterContextPipeline(orchestrator)
        self.writing = ChapterWritingPipeline(orchestrator)
        self.postprocess = ChapterPostProcessPipeline(orchestrator)

    # A checkpoint left at status=running for longer than this is from a
    # dead/killed process (stage failures persist "failed" synchronously).
    STALE_RUNNING_SECONDS = 30 * 60

    async def execute(self, pipeline_context: ChapterPipelineContext) -> dict:
        self._begin_artifact_buffer(pipeline_context)
        try:
            self._sweep_stale_checkpoints(pipeline_context)
            self._hydrate_resume_checkpoint(pipeline_context)
            await self._run_stage("chapter_preparation", self.preparation, pipeline_context)
            await self._run_stage("chapter_planning", self.planning, pipeline_context)
            await self._run_stage("chapter_context", self.context, pipeline_context)
            await self._run_stage("chapter_writing", self.writing, pipeline_context)
            result = await self._run_stage("chapter_postprocess", self.postprocess, pipeline_context)
            self._persist_metric_artifact(pipeline_context)
            self._persist_issue_artifact(pipeline_context)
            self._persist_summary_artifact(pipeline_context, success=result.success)
            self._persist_checkpoint_file(
                pipeline_context,
                status="completed" if result.success else "failed",
                current_stage="chapter_postprocess",
            )
            self._flush_artifact_buffer(pipeline_context)
            await self._emit_chapter_quality_event(pipeline_context, result)
            return {
                "success": result.success,
                "output": result.output,
                "metadata": self._build_metadata(pipeline_context),
            }
        except Exception:
            self._flush_artifact_buffer(pipeline_context)
            raise
        finally:
            self._end_artifact_buffer(pipeline_context)

    async def _emit_chapter_quality_event(self, ctx: ChapterPipelineContext, postprocess_result) -> None:
        """Emit a chapter_quality event so the UI can see score/grade/revision/usage.

        章节质量（score/grade）、自动修文结果与全章 token 用量此前只落 artifact，
        前端不可见；现在经进度回调推送一条汇总（best-effort，不影响管线结果）。
        """
        try:
            emit = getattr(self.orch, "_emit_progress", None)
            if not callable(emit):
                return
            output = getattr(postprocess_result, "output", None) or {}
            quality = output.get("chapter_quality") or {}
            if not quality:
                return
            chapter_id = None
            if ctx.preparation is not None:
                chapter_id = ctx.preparation.chapter_id
            auto_revision = {}
            for step in getattr(postprocess_result, "steps", None) or []:
                if isinstance(step, dict) and step.get("name") == "auto_revision":
                    auto_revision = step
                    break
            usage_total = {}
            try:
                usage_total = ctx.metrics_to_artifact().get("usage_total") or {}
            except Exception:
                pass
            parts = []
            if chapter_id is not None:
                parts.append(f"第{chapter_id}章")
            parts.append(f"质量 {quality.get('grade', '-')}({quality.get('score', '-')}/100)")
            if auto_revision.get("accepted") is True:
                parts.append(f"自动修文 {auto_revision.get('old_score')}→{auto_revision.get('new_score')} 已接受")
            elif auto_revision.get("accepted") is False:
                parts.append(f"自动修文 {auto_revision.get('old_score')}→{auto_revision.get('new_score')} 未提升，保留原文")
            if usage_total.get("total_tokens"):
                usage_bits = [f"{usage_total['total_tokens']} tokens"]
                rate = usage_total.get("cache_hit_rate")
                if rate:
                    usage_bits.append(f"缓存命中 {int(rate * 100)}%")
                parts.append("·".join(usage_bits))
            await emit({
                "type": "chapter_quality",
                "chapter_id": chapter_id,
                "score": quality.get("score"),
                "grade": quality.get("grade"),
                "review_required": bool(quality.get("review_required")),
                "auto_revision": {
                    "accepted": auto_revision.get("accepted"),
                    "old_score": auto_revision.get("old_score"),
                    "new_score": auto_revision.get("new_score"),
                } if auto_revision else {},
                "usage_total": usage_total,
                "message": " ".join(parts),
            })
        except Exception as exc:  # best-effort: never break the pipeline
            _logger.warning(f"chapter_quality event emit failed (non-fatal): {exc}")

    async def _run_stage(self, name: str, stage, ctx: ChapterPipelineContext):
        if self._can_skip_stage(name, ctx):
            ctx.add_stage_metric(
                stage=name,
                success=True,
                duration_ms=0.0,
                resumed=True,
            )
            ctx.record_artifact(name, ctx.resume_state.get(name) or {})
            self._persist_checkpoint_file(ctx, status="running", current_stage=name)
            return getattr(ctx, self.STAGE_ATTRS[name])

        started = time.perf_counter()
        usage_before = self._usage_snapshot()
        try:
            timeout = self._stage_timeout(ctx)
            if timeout > 0:
                result = await asyncio.wait_for(stage.run(ctx), timeout=timeout)
            else:
                result = await stage.run(ctx)
        except Exception as exc:
            stage_usage = usage_delta(usage_before, self._usage_snapshot())
            ctx.add_stage_metric(
                stage=name,
                success=False,
                duration_ms=(time.perf_counter() - started) * 1000,
                error_type=type(exc).__name__,
                error=str(exc),
                usage_delta=stage_usage,
            )
            ctx.add_issue(
                stage=name,
                code="stage_failed",
                message=str(exc),
                severity="error",
                details={"error_type": type(exc).__name__},
            )
            self._persist_failure_artifact(name, ctx, exc)
            self._persist_metric_artifact(ctx)
            self._persist_issue_artifact(ctx)
            self._persist_summary_artifact(ctx, success=False)
            self._persist_checkpoint_file(ctx, status="failed", current_stage=name)
            raise

        stage_usage = usage_delta(usage_before, self._usage_snapshot())
        budget_check = self._stage_budget_check(ctx, name, stage_usage)
        budget_blocked = bool(budget_check.get("should_block"))
        budget_error = self._budget_error_message(name, budget_check) if budget_blocked else ""
        ctx.add_stage_metric(
            stage=name,
            success=not budget_blocked,
            duration_ms=(time.perf_counter() - started) * 1000,
            error_type="StageBudgetExceeded" if budget_blocked else "",
            error=budget_error,
            usage_delta=stage_usage,
            budget_check=budget_check,
        )
        self._record_stage_budget_issue(ctx, name, budget_check)
        data = result.to_artifact() if hasattr(result, "to_artifact") else {}
        ctx.record_artifact(name, data)
        ctx.record_resume_state(name, result)
        self._persist_stage_artifact(name, ctx, data)
        if budget_blocked:
            self._persist_metric_artifact(ctx)
            self._persist_issue_artifact(ctx)
            self._persist_summary_artifact(ctx, success=False)
            self._persist_checkpoint_file(ctx, status="failed", current_stage=name)
            raise RuntimeError(budget_error)
        self._persist_checkpoint_file(ctx, status="running", current_stage=name)
        return result

    @staticmethod
    def _usage_snapshot() -> dict:
        try:
            return get_token_usage_totals()
        except Exception:
            return {}

    def _begin_artifact_buffer(self, ctx: ChapterPipelineContext) -> None:
        begin = getattr(self.orch, "_begin_engine_artifact_buffer", None)
        if callable(begin):
            begin(ctx)

    def _flush_artifact_buffer(self, ctx: ChapterPipelineContext) -> None:
        flush = getattr(self.orch, "_flush_engine_artifacts", None)
        if callable(flush):
            flush(ctx)

    def _end_artifact_buffer(self, ctx: ChapterPipelineContext) -> None:
        end = getattr(self.orch, "_end_engine_artifact_buffer", None)
        if callable(end):
            end(ctx)

    def _stage_budget_check(self, ctx: ChapterPipelineContext, stage: str, stage_usage: dict) -> dict:
        config = dict(getattr(self.orch, "model_config", {}) or {})
        config.update(ctx.model_config or {})
        try:
            return StageBudgetGuard(config).check(stage, int((stage_usage or {}).get("total_tokens") or 0))
        except Exception as exc:
            return {
                "stage": stage,
                "spent_tokens": int((stage_usage or {}).get("total_tokens") or 0),
                "status": "unavailable",
                "should_skip_expensive_steps": False,
                "should_block": False,
                "error": str(exc),
            }

    def _record_stage_budget_issue(self, ctx: ChapterPipelineContext, stage: str, budget_check: dict) -> None:
        status = str((budget_check or {}).get("status") or "ok")
        if status not in {"warn", "blocked"}:
            return
        severity = "error" if status == "blocked" else "warning"
        code = "stage_budget_exceeded" if status == "blocked" else "stage_budget_warn"
        ctx.add_issue(
            stage=stage,
            code=code,
            message=self._budget_error_message(stage, budget_check),
            severity=severity,
            details=budget_check,
        )

    @staticmethod
    def _budget_error_message(stage: str, budget_check: dict) -> str:
        spent = int((budget_check or {}).get("spent_tokens") or 0)
        soft = int((budget_check or {}).get("soft_limit") or 0)
        hard = int((budget_check or {}).get("hard_limit") or 0)
        if str((budget_check or {}).get("status")) == "blocked":
            return f"{stage} token budget exceeded: spent={spent}, hard_limit={hard}"
        return f"{stage} token budget warning: spent={spent}, soft_limit={soft}, hard_limit={hard}"

    def _persist_stage_artifact(self, name: str, ctx: ChapterPipelineContext, data: dict) -> None:
        chapter_id = None
        if ctx.preparation is not None:
            chapter_id = ctx.preparation.chapter_id
        try:
            self.orch._save_engine_artifact(
                name,
                data,
                chapter_id=chapter_id,
                summary=f"{name} completed",
            )
        except Exception as exc:
            self._record_persistence_issue(ctx, name, exc, code="stage_artifact_persist_failed")

    def _persist_failure_artifact(self, name: str, ctx: ChapterPipelineContext, exc: Exception) -> None:
        chapter_id = None
        if ctx.preparation is not None:
            chapter_id = ctx.preparation.chapter_id
        data = {
            "failed_stage": name,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "completed_artifacts": list(ctx.artifacts.keys()),
            "traceback": traceback.format_exc(limit=8),
        }
        ctx.record_artifact("chapter_pipeline_error", data)
        try:
            self.orch._save_engine_artifact(
                "chapter_pipeline_error",
                data,
                chapter_id=chapter_id,
                summary=f"{name} failed: {type(exc).__name__}",
            )
        except Exception as exc:
            self._record_persistence_issue(ctx, "chapter_pipeline_error", exc, code="failure_artifact_persist_failed")

    def _persist_issue_artifact(self, ctx: ChapterPipelineContext) -> None:
        if not ctx.issues:
            return
        chapter_id = None
        if ctx.preparation is not None:
            chapter_id = ctx.preparation.chapter_id
        data = ctx.issues_to_artifact()
        ctx.record_artifact("pipeline_issues", data)
        try:
            self.orch._save_engine_artifact(
                "pipeline_issues",
                data,
                chapter_id=chapter_id,
                summary=f"{data.get('issue_count', 0)} pipeline issues",
            )
        except Exception as exc:
            _logger.warning(f"Failed to persist pipeline_issues artifact: {exc}")

    def _persist_metric_artifact(self, ctx: ChapterPipelineContext) -> None:
        if not ctx.stage_metrics:
            return
        chapter_id = None
        if ctx.preparation is not None:
            chapter_id = ctx.preparation.chapter_id
        data = ctx.metrics_to_artifact()
        ctx.record_artifact("pipeline_metrics", data)
        try:
            self.orch._save_engine_artifact(
                "pipeline_metrics",
                data,
                chapter_id=chapter_id,
                summary=(
                    f"{data.get('stage_count', 0)} stages, "
                    f"{data.get('total_duration_ms', 0)}ms"
                ),
            )
        except Exception as exc:
            self._record_persistence_issue(ctx, "pipeline_metrics", exc, code="metric_artifact_persist_failed")

    def _persist_summary_artifact(self, ctx: ChapterPipelineContext, success: bool = True) -> None:
        chapter_id = None
        if ctx.preparation is not None:
            chapter_id = ctx.preparation.chapter_id
        data = ctx.summary_to_artifact(success=success, include_self=True)
        ctx.record_artifact("pipeline_summary", data)
        try:
            self.orch._save_engine_artifact(
                "pipeline_summary",
                data,
                chapter_id=chapter_id,
                summary=(
                    f"success={data.get('success')} "
                    f"issues={data.get('issue_count', 0)} "
                    f"duration={data.get('total_duration_ms', 0)}ms"
                ),
            )
        except Exception as exc:
            self._record_persistence_issue(ctx, "pipeline_summary", exc, code="summary_artifact_persist_failed")

    @staticmethod
    def _stage_timeout(ctx: ChapterPipelineContext) -> float:
        """Per-stage wall-clock limit; a hung LLM call must become a failed
        checkpoint instead of an eternal status=running (test9 chapter_005)."""
        try:
            raw = (ctx.model_config or {}).get("stage_timeout_seconds", 1800)
            return float(raw)
        except (TypeError, ValueError):
            return 1800.0

    def _sweep_stale_checkpoints(self, ctx: ChapterPipelineContext) -> None:
        """Mark long-stale running checkpoints as failed so they become
        resumable instead of looking forever in-flight. Keeps resume_state."""
        raw = ctx.raw_context or {}
        work_path = raw.get("work_path") or raw.get("project_path") or ""
        if not work_path:
            return
        folder = Path(work_path).expanduser().resolve() / ".novel" / "pipeline_checkpoints"
        if not folder.is_dir():
            return
        import json
        now = time.time()
        for path in folder.glob("chapter_*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or data.get("status") != "running":
                    continue
                age = now - path.stat().st_mtime
                try:
                    updated = datetime.fromisoformat(str(data.get("updated_at") or ""))
                    age = max(age, now - updated.timestamp())
                except (TypeError, ValueError):
                    pass
                if age < self.STALE_RUNNING_SECONDS:
                    continue
                data["status"] = "failed"
                data["last_error"] = (
                    "stale running checkpoint: process likely terminated mid-stage; "
                    "marked failed by sweep and safe to resume"
                )
                data["updated_at"] = datetime.now().isoformat(timespec="seconds")
                from ..core.storage import write_file
                write_file(path, data)
                _logger.warning(
                    f"Swept stale running checkpoint {path.name} (age {int(age)}s) -> failed"
                )
            except Exception as exc:
                _logger.warning(f"Stale checkpoint sweep skipped {path.name}: {exc}")

    def _persist_checkpoint_file(
        self,
        ctx: ChapterPipelineContext,
        status: str,
        current_stage: str,
    ) -> None:
        path = self._checkpoint_file_path(ctx)
        if path is None:
            return
        try:
            from ..core.storage import write_file

            chapter_id = ctx.preparation.chapter_id if ctx.preparation is not None else None
            data = {
                "schema_version": "1.1",
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "work_id": ctx.work_id,
                "user_message": ctx.user_message,
                "resume_strategy": "restart_chapter_pipeline",
                "resume_supported": True,
                "stage_resume_supported": True,
                "resume_note": "Completed stages with resume_state can be skipped; otherwise the chapter pipeline restarts with the same user message.",
                "raw_context_keys": sorted((ctx.raw_context or {}).keys()),
                "resume_state": ctx.resume_state,
                "chapter_id": chapter_id,
                "status": status,
                "current_stage": current_stage,
                "completed_stages": [
                    metric.stage for metric in ctx.stage_metrics if metric.success
                ],
                "failed_stages": [
                    metric.stage for metric in ctx.stage_metrics if not metric.success
                ],
                "artifacts": list(ctx.artifacts.keys()),
                "generation_mode": ctx.generation_mode,
                "budget": ctx.budget,
                "issues": [issue.to_dict() for issue in ctx.issues],
                "metrics": [metric.to_dict() for metric in ctx.stage_metrics],
                "last_error": self._last_stage_error(ctx),
                "chapter_quality": self._chapter_quality(ctx),
                "summary": ctx.artifacts.get("pipeline_summary") or ctx.summary_to_artifact(
                    success=status == "completed",
                    include_self="pipeline_summary" in ctx.artifacts,
                ),
            }
            if hasattr(self.orch, "_to_jsonable"):
                data = self.orch._to_jsonable(data)
            write_file(path, data)
        except Exception as exc:
            _logger.warning(f"Failed to persist chapter pipeline checkpoint: {exc}")

    def _checkpoint_file_path(self, ctx: ChapterPipelineContext):
        raw = ctx.raw_context or {}
        work_path = raw.get("work_path") or raw.get("project_path") or ""
        if not work_path:
            return None
        chapter_id = None
        if ctx.preparation is not None:
            chapter_id = ctx.preparation.chapter_id
        else:
            chapter_id = raw.get("chapter_id") or raw.get("chapter_index") or 1
        chapter_num = self._coerce_chapter_number(chapter_id)
        return (
            Path(work_path).expanduser().resolve()
            / ".novel"
            / "pipeline_checkpoints"
            / f"chapter_{chapter_num:03d}.json"
        )

    def _hydrate_resume_checkpoint(self, ctx: ChapterPipelineContext) -> None:
        raw = ctx.raw_context or {}
        checkpoint_path = raw.get("resume_checkpoint_path") or raw.get("checkpoint_path")
        if not (raw.get("resume_from_checkpoint") or checkpoint_path):
            return
        if not checkpoint_path:
            path = self._checkpoint_file_path(ctx)
        else:
            path = Path(str(checkpoint_path)).expanduser()
        if not path or not path.exists():
            ctx.add_issue(
                stage="chapter_pipeline",
                code="resume_checkpoint_missing",
                message=f"Checkpoint not found: {path}",
                severity="warning",
            )
            return
        try:
            import json
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            ctx.add_issue(
                stage="chapter_pipeline",
                code="resume_checkpoint_unreadable",
                message=str(exc),
                severity="warning",
            )
            return

        ctx.resume_from_checkpoint = True
        ctx.resume_checkpoint_path = str(path)
        ctx.resume_state = dict(data.get("resume_state") or {})
        ctx.resume_completed_stages = [
            stage for stage in (data.get("completed_stages") or [])
            if stage in self.STAGE_ATTRS
        ]
        self._restore_stage_results(ctx)
        ctx.add_issue(
            stage="chapter_pipeline",
            code="resume_checkpoint_loaded",
            message=f"Loaded checkpoint with {len(ctx.resume_completed_stages)} completed stages",
            severity="info",
            details={"checkpoint_path": str(path)},
        )

    def _restore_stage_results(self, ctx: ChapterPipelineContext) -> None:
        state = ctx.resume_state or {}
        if "chapter_preparation" in state:
            ctx.preparation = ChapterPreparationResult.from_resume_state(state["chapter_preparation"])
            ctx.generation_mode = ctx.preparation.generation_mode
            ctx.generation_mode_score = ctx.preparation.generation_mode_score
            ctx.generation_mode_reason = ctx.preparation.generation_mode_reason
            ctx.generation_mode_source = ctx.preparation.generation_mode_source
            ctx.budget = ctx.preparation.budget
        if "chapter_planning" in state:
            ctx.planning = ChapterPlanningResult.from_resume_state(state["chapter_planning"])
        if "chapter_context" in state:
            ctx.context_result = ChapterContextResult.from_resume_state(state["chapter_context"])
        if "chapter_writing" in state:
            ctx.writing = ChapterWritingResult.from_resume_state(state["chapter_writing"])

    def _can_skip_stage(self, name: str, ctx: ChapterPipelineContext) -> bool:
        if not ctx.resume_from_checkpoint:
            return False
        if name not in ctx.resume_completed_stages:
            return False
        return getattr(ctx, self.STAGE_ATTRS.get(name, ""), None) is not None

    @staticmethod
    def _coerce_chapter_number(value) -> int:
        try:
            if value in (None, ""):
                return 1
            text = str(value).strip()
            if text.isdigit():
                return max(int(text), 1)
            match = re.search(r"\d+", text)
            if match:
                return max(int(match.group(0)), 1)
        except (TypeError, ValueError):
            pass
        return 1

    @staticmethod
    def _last_stage_error(ctx: ChapterPipelineContext) -> dict:
        for metric in reversed(ctx.stage_metrics):
            if not metric.success:
                return {
                    "stage": metric.stage,
                    "error_type": metric.error_type,
                    "error": metric.error,
                }
        return {}

    def _build_metadata(self, ctx: ChapterPipelineContext) -> dict:
        chapter_id = None
        if ctx.preparation is not None:
            chapter_id = ctx.preparation.chapter_id
        checkpoint_path = self._checkpoint_file_path(ctx)
        return {
            "chapter_id": chapter_id,
            "pipeline_artifacts": list(ctx.artifacts.keys()),
            "pipeline_stage_count": len(ctx.artifacts),
            "generation_mode": ctx.generation_mode,
            "generation_mode_reason": ctx.generation_mode_reason,
            "generation_mode_score": ctx.generation_mode_score,
            "generation_mode_source": ctx.generation_mode_source,
            "budget": ctx.budget,
            "pipeline_issue_count": len(ctx.issues),
            "pipeline_issues": [issue.to_dict() for issue in ctx.issues],
            "pipeline_metrics": [metric.to_dict() for metric in ctx.stage_metrics],
            "pipeline_total_duration_ms": ctx.metrics_to_artifact().get("total_duration_ms", 0.0),
            "pipeline_slowest_stage": ctx.metrics_to_artifact().get("slowest_stage", ""),
            "pipeline_summary": ctx.artifacts.get(
                "pipeline_summary",
                ctx.summary_to_artifact(
                    success=ctx.postprocess.success if ctx.postprocess is not None else not ctx.issues,
                    include_self=True,
                ),
            ),
            "pipeline_checkpoint_path": str(checkpoint_path) if checkpoint_path else "",
            "chapter_quality": self._chapter_quality(ctx),
        }

    def _chapter_quality(self, ctx: ChapterPipelineContext) -> dict:
        if ctx.postprocess is not None:
            quality = (ctx.postprocess.output or {}).get("chapter_quality") or {}
            if quality:
                return quality
        postprocess = ctx.artifacts.get("chapter_postprocess") or {}
        quality = postprocess.get("chapter_quality") or {}
        return quality if isinstance(quality, dict) else {}

    def _record_persistence_issue(
        self,
        ctx: ChapterPipelineContext,
        artifact_type: str,
        exc: Exception,
        code: str,
    ) -> None:
        _logger.warning(f"Failed to persist {artifact_type}: {exc}")
        ctx.add_issue(
            stage="chapter_pipeline",
            code=code,
            message=str(exc),
            severity="warning",
            details={
                "artifact_type": artifact_type,
                "error_type": type(exc).__name__,
            },
        )
