"""shared pipeline methods for AgentOrchestrator.

Split from pipeline_mixin.py (OPT-03) by domain. Method names and signatures
are unchanged; the aggregator PipelineMethodsMixin combines all domain mixins.
"""

import json
import re
from dataclasses import asdict, is_dataclass
from typing import Dict, List, Optional, Any
from ..character.character_profile import CharacterProfile
from ..core.chapter_number import parse_chapter_number
from ..core.logger import get_logger as _get_logger
from ..outline_guard import aensure_chapter_plan, ensure_chapter_plan
from ..world.context_builder import CharacterDecision
from ..world.plot_engine import PlotDecision

_logger = _get_logger("orchestrator.pipeline")


class SharedPipelineService:
    """shared domain pipeline methods（v7.8 P5b：原 PipelineSharedMixin 实现）。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def _save_engine_artifact(self, artifact_type: str, data: dict,
                              chapter_id: int = None, summary: str = "",
                              flush: bool = False) -> None:
        """Persist optional engine output without interrupting generation."""
        try:
            artifact = self._build_engine_artifact(artifact_type, data)
            ctx = getattr(self.orch, "_engine_artifact_buffer_ctx", None)
            if ctx is not None and not flush:
                self._queue_engine_artifact(
                    ctx, artifact_type, artifact,
                    chapter_id=chapter_id, summary=summary,
                )
                return
            self._save_engine_artifact_now(artifact_type, artifact, chapter_id, summary)
        except Exception as e:
            _logger.error(f"save artifact '{artifact_type}' failed (non-fatal): {e}")

    def _build_engine_artifact(self, artifact_type: str, data: dict) -> dict:
        from ..artifacts import create_artifact, validate_artifact

        payload = self.orch._to_jsonable(data or {})
        artifact = create_artifact(
            artifact_type=artifact_type,
            payload=payload if isinstance(payload, dict) else {"value": payload},
            producer=self.orch.__class__.__name__,
            stage="orchestrator",
        )
        validation_errors = validate_artifact(artifact)
        if validation_errors:
            artifact["validation_errors"] = validation_errors
        return artifact

    def _save_engine_artifact_now(self, artifact_type: str, artifact: dict,
                                  chapter_id: int = None, summary: str = "") -> None:
        self.orch.world_state_db.ensure_work(self.orch.work_id)
        self.orch.world_state_db.save_engine_artifact(
            self.orch.work_id, artifact_type, artifact,
            chapter_id=chapter_id, summary=summary,
        )

    def _begin_engine_artifact_buffer(self, ctx) -> None:
        self.orch._engine_artifact_buffer_ctx = ctx

    def _end_engine_artifact_buffer(self, ctx) -> None:
        if getattr(self.orch, "_engine_artifact_buffer_ctx", None) is ctx:
            self.orch._engine_artifact_buffer_ctx = None

    def _queue_engine_artifact(self, ctx, artifact_type: str, data: dict,
                               chapter_id: int = None, summary: str = "") -> None:
        ctx.pending_engine_artifacts.append({
            "artifact_type": artifact_type,
            "data": data,
            "chapter_id": chapter_id,
            "summary": summary,
        })

    def _flush_engine_artifacts(self, ctx) -> None:
        pending = list(getattr(ctx, "pending_engine_artifacts", []) or [])
        if not pending:
            return
        try:
            save_batch = getattr(self.orch.world_state_db, "save_engine_artifacts_batch", None)
            if callable(save_batch):
                save_batch(self.orch.work_id, pending)
            else:
                self.orch.world_state_db.ensure_work(self.orch.work_id)
                for item in pending:
                    self.orch.world_state_db.save_engine_artifact(
                        self.orch.work_id,
                        item.get("artifact_type", ""),
                        item.get("data") or {},
                        chapter_id=item.get("chapter_id"),
                        summary=item.get("summary", ""),
                    )
            ctx.pending_engine_artifacts.clear()
        except Exception as e:
            _logger.error(f"flush engine artifacts failed (non-fatal): {e}")
            if hasattr(ctx, "add_issue"):
                ctx.add_issue(
                    stage="chapter_pipeline",
                    code="engine_artifact_flush_failed",
                    message=str(e),
                    severity="warning",
                    details={
                        "pending_count": len(pending),
                        "error_type": type(e).__name__,
                    },
                )

    def _to_jsonable(self, value: Any) -> Any:
        """Convert dataclasses and lightweight objects into JSON-safe values."""
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if is_dataclass(value):
            return self.orch._to_jsonable(asdict(value))
        if isinstance(value, dict):
            return {str(k): self.orch._to_jsonable(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [self.orch._to_jsonable(v) for v in value]
        if hasattr(value, "to_dict") and callable(value.to_dict):
            return self.orch._to_jsonable(value.to_dict())
        if hasattr(value, "__dict__"):
            return self.orch._to_jsonable(vars(value))
        return str(value)

    # V4/V5/V6 orphaned modules — all wired

    def _ensure_chapter_plan_before_write(self, context: Dict[str, Any]) -> None:
        """Ensure outline and timeline items exist before chapter writing."""
        work_path = context.get("work_path")
        if not work_path or context.get("_skip_chapter_plan_guard"):
            return
        chapter_no = self.orch._outline_guard_chapter_no(context)
        if chapter_no <= 0:
            return
        try:
            ensure_chapter_plan(
                work_path,
                chapter_no,
                self.orch.model_config,
                context=context,
                batch_size=int(self.orch.model_config.get("outline_guard_batch_size", 10) or 10),
            )
        except Exception as e:
            _logger.warning(f"Chapter plan guard failed (non-fatal): {e}")

    async def _aensure_chapter_plan_before_write(self, context: Dict[str, Any]) -> None:
        """Async chapter plan guard for async writing entry points."""
        work_path = context.get("work_path")
        if not work_path or context.get("_skip_chapter_plan_guard"):
            return
        chapter_no = self.orch._outline_guard_chapter_no(context)
        if chapter_no <= 0:
            return
        try:
            outline_async_llm_fn = (
                self.orch._stage_async_llm_fn("outline")
                if hasattr(self.orch, "_stage_async_llm_fn")
                else None
            )
            timeline_async_llm_fn = (
                self.orch._stage_async_llm_fn("timeline")
                if hasattr(self.orch, "_stage_async_llm_fn")
                else None
            )
            await aensure_chapter_plan(
                work_path,
                chapter_no,
                self.orch.model_config,
                context=context,
                batch_size=int(self.orch.model_config.get("outline_guard_batch_size", 10) or 10),
                outline_async_llm_fn=outline_async_llm_fn,
                timeline_async_llm_fn=timeline_async_llm_fn,
            )
        except Exception as e:
            _logger.warning(f"Chapter plan guard failed (non-fatal): {e}")

    @staticmethod
    def _outline_guard_chapter_no(context: Dict[str, Any]) -> int:
        raw = context.get("chapter_id") or context.get("chapter_index") or ""
        if isinstance(raw, (int, float)):
            return max(int(raw), 0)
        text = str(raw or "").strip()
        if text.isdigit():
            return int(text)
        match = re.search(r"\d+", text)
        return int(match.group(0)) if match else 0

    def _format_roles_for_writer(self, roles_text: str) -> str:
        """从角色数据中提取紧凑摘要，确保所有角色信息都能传给写作 LLM

        按分级渲染：
        - 主要角色：[主要角色]（身份）| 性格…
        - 次要角色：[次要角色·标签] 描述
        """
        import json as _json
        compact_lines = ["【作品已设定角色（必须严格遵循，不可替换或自创角色）】"]

        # Try to parse as JSON (characters.json format)
        try:
            roles_data = _json.loads(str(roles_text))
            if isinstance(roles_data, dict):
                from ..character.tier import is_minor
                for char_id, char_info in roles_data.items():
                    if not isinstance(char_info, dict):
                        continue
                    name = char_info.get("name", "未知")
                    status = char_info.get("status", "active")
                    status_labels = {"active": "活跃", "dormant": "休眠", "retired": "退场", "dead": "死亡"}
                    status_label = status_labels.get(status, status)

                    if is_minor(char_info):
                        role_tag = char_info.get("role_tag", "")
                        description = char_info.get("description", "")
                        entry = f"- {name} [次要角色{'·' + role_tag if role_tag else ''}]"
                        if status != "active":
                            entry += f" ({status_label})"
                        if description:
                            entry += f" {description}"
                        compact_lines.append(entry)
                        continue

                    identity = char_info.get("identity", "")
                    personality = char_info.get("personality", "")
                    goals = char_info.get("goals", "")
                    speech = char_info.get("speech_style", "")
                    entry = f"- {name} [主要角色]"
                    if status != "active":
                        entry += f" ({status_label})"
                    if identity:
                        entry += f"（{identity}）"
                    if personality:
                        entry += f" | 性格: {personality}"
                    if goals:
                        entry += f" | 目标: {str(goals)[:80]}"
                    if speech:
                        entry += f" | 说话: {str(speech)[:60]}"
                    compact_lines.append(entry)

                return "\n".join(compact_lines)
        except Exception:
            pass

        # Fallback: use raw text, trimmed to include more chars than before
        raw = str(roles_text).strip()
        if len(raw) > 2000:
            raw = raw[:2000] + "\n...(已截断)"
        compact_lines.append(raw)
        return "\n".join(compact_lines)
