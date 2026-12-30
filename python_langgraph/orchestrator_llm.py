"""LLM completion/config plumbing for AgentOrchestrator (extracted mixin).

Stage-aware completion, cross-provider fallback, response cache, and Context OS
prompt assembly. All state (model_config, caches) lives on AgentOrchestrator and
resolves via MRO."""

from .core.llm import async_complete
from .core.llm import complete
from .llm.policies.fallback import (
    CREATIVE_STAGES as _CREATIVE_STAGES_SET,
    build_fallback_configs,
    is_creative_stage,
)
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
import hashlib
import json
from .core.logger import get_logger as _get_logger
_logger = _get_logger("orchestrator")


class LlmCompletionMixin:
    def _llm_fn(self, system: str, user: str) -> str:
        """LLM 调用包装（供新模块使用）"""
        return self._complete_with_config(self.model_config, system, user)

    def _stage_llm_fn(self, stage: str) -> Callable[[str, str], str]:
        """Return an LLM callable using optional per-stage model profile."""
        cfg = self._model_config_for_stage(stage)
        allow_fallback = not self._is_creative_stage(stage)
        return lambda system, user: self._complete_with_config(
            cfg, system, user, allow_fallback=allow_fallback
        )

    def _stage_async_llm_fn(self, stage: str) -> Callable[[str, str], Awaitable[str]]:
        """Return an async LLM callable using optional per-stage model profile."""
        cfg = self._model_config_for_stage(stage)
        allow_fallback = not self._is_creative_stage(stage)

        async def call(system: str, user: str) -> str:
            return await self._async_complete_with_config(
                cfg, system, user, allow_fallback=allow_fallback
            )

        return call

    @staticmethod
    def _normalize_model_config(model_config: Dict[str, Any]) -> Dict[str, Any]:
        """唯一实现见 core/model_config.py。"""
        from .core.model_config import normalize_model_config

        return normalize_model_config(model_config)

    def _model_config_for_stage(self, stage: str) -> Dict[str, Any]:
        cfg = self._normalize_model_config(self.model_config or {})
        try:
            from .generation_modes.budget import StageModelRouter
            risk_scores = cfg.get("stage_risk_scores") or {}
            risk_score = int((risk_scores or {}).get(stage, 0)) if isinstance(risk_scores, dict) else 0
            routed = StageModelRouter(cfg).route(
                stage,
                risk_score=risk_score,
                budget_pressure=str(cfg.get("budget_pressure") or cfg.get("budget_stage_pressure") or "none"),
                cache_hit_rate=cfg.get("cache_hit_rate"),
            )
            cfg.update({key: value for key, value in routed.items() if value not in (None, "")})
        except Exception:
            profile = cfg.get("model_profile") or cfg.get("stage_model_profile") or {}
            override = profile.get(stage, {}) if isinstance(profile, dict) else {}
            if isinstance(override, dict):
                cfg.update(override)
        return self._normalize_model_config(cfg)

    # Stages that produce reader-facing prose. Cross-provider fallback is
    # suppressed for these (P6): a backup model would drift the voice, so a
    # creative step should rather fail and retry on its primary provider.
    _CREATIVE_STAGES = _CREATIVE_STAGES_SET

    @classmethod
    def _is_creative_stage(cls, stage: str) -> bool:
        return is_creative_stage(stage)

    def _complete_with_config(
        self,
        cfg: Dict[str, Any],
        system: str,
        user: str,
        cache_hint: Dict[str, Any] | None = None,
        allow_fallback: bool = True,
    ) -> str:
        cfg = self._normalize_model_config(cfg)
        cache_key = self._llm_response_cache_key(cfg, system, user)
        if cache_key:
            cache = getattr(self, "_llm_response_cache", None)
            if cache is None:
                self._llm_response_cache = {}
                cache = self._llm_response_cache
            if cache_key in cache:
                return cache[cache_key]
        attempts = [cfg, *(self._fallback_model_configs(cfg) if allow_fallback else [])]
        errors = []
        for index, attempt_cfg in enumerate(attempts):
            attempt_cfg = self._normalize_model_config(attempt_cfg)
            attempt_cache_hint = cache_hint if self._provider_context_cache_enabled(attempt_cfg) else None
            try:
                result = complete(
                    system=system,
                    user=user,
                    provider=attempt_cfg.get("provider", "openai_compatible"),
                    api_key=attempt_cfg.get("api_key", ""),
                    base_url=attempt_cfg.get("base_url", ""),
                    model=attempt_cfg.get("model", "gpt-4o-mini"),
                    chat_path=attempt_cfg.get("chat_path", ""),
                    anthropic_version=attempt_cfg.get("anthropic_version", "2023-06-01"),
                    temperature=attempt_cfg.get("temperature", 0.75),
                    max_tokens=attempt_cfg.get("max_tokens", 800),
                    proxy=attempt_cfg.get("proxy", ""),
                    timeout=int(attempt_cfg.get("timeout", 180) or 180),
                    cache_hint=attempt_cache_hint,
                )
                if cache_key:
                    self._llm_response_cache[cache_key] = result
                    self._trim_llm_response_cache(cfg)
                return result
            except Exception as exc:
                errors.append(f"{attempt_cfg.get('model', 'unknown')}: {exc}")
                if index < len(attempts) - 1:
                    next_cfg = self._normalize_model_config(attempts[index + 1])
                    switched = next_cfg.get("provider", "") != attempt_cfg.get("provider", "")
                    _logger.warning(
                        "LLM stage fallback",
                        extra={
                            "failed_model": attempt_cfg.get("model", ""),
                            "failed_provider": attempt_cfg.get("provider", ""),
                            "next_model": next_cfg.get("model", ""),
                            "next_provider": next_cfg.get("provider", ""),
                            "provider_switch": switched,
                            "error": str(exc),
                        },
                    )
                    self._emit_progress_soon({
                        "type": "provider_switch",
                        "provider_switch": switched,
                        "failed_model": attempt_cfg.get("model", ""),
                        "failed_provider": attempt_cfg.get("provider", ""),
                        "next_model": next_cfg.get("model", ""),
                        "next_provider": next_cfg.get("provider", ""),
                        "error": str(exc),
                    })
                    continue
                raise Exception("LLM failed after fallbacks: " + " | ".join(errors))

    async def _async_complete_with_config(
        self,
        cfg: Dict[str, Any],
        system: str,
        user: str,
        cache_hint: Dict[str, Any] | None = None,
        allow_fallback: bool = True,
    ) -> str:
        cfg = self._normalize_model_config(cfg)
        cache_key = self._llm_response_cache_key(cfg, system, user)
        if cache_key:
            cache = getattr(self, "_llm_response_cache", None)
            if cache is None:
                self._llm_response_cache = {}
                cache = self._llm_response_cache
            if cache_key in cache:
                return cache[cache_key]
        attempts = [cfg, *(self._fallback_model_configs(cfg) if allow_fallback else [])]
        errors = []
        for index, attempt_cfg in enumerate(attempts):
            attempt_cfg = self._normalize_model_config(attempt_cfg)
            attempt_cache_hint = cache_hint if self._provider_context_cache_enabled(attempt_cfg) else None
            try:
                result = await async_complete(
                    system=system,
                    user=user,
                    provider=attempt_cfg.get("provider", "openai_compatible"),
                    api_key=attempt_cfg.get("api_key", ""),
                    base_url=attempt_cfg.get("base_url", ""),
                    model=attempt_cfg.get("model", "gpt-4o-mini"),
                    chat_path=attempt_cfg.get("chat_path", ""),
                    anthropic_version=attempt_cfg.get("anthropic_version", "2023-06-01"),
                    temperature=attempt_cfg.get("temperature", 0.75),
                    max_tokens=attempt_cfg.get("max_tokens", 800),
                    proxy=attempt_cfg.get("proxy", ""),
                    timeout=int(attempt_cfg.get("timeout", 180) or 180),
                    cache_hint=attempt_cache_hint,
                )
                if cache_key:
                    self._llm_response_cache[cache_key] = result
                    self._trim_llm_response_cache(cfg)
                return result
            except Exception as exc:
                errors.append(f"{attempt_cfg.get('model', 'unknown')}: {exc}")
                if index < len(attempts) - 1:
                    next_cfg = self._normalize_model_config(attempts[index + 1])
                    switched = next_cfg.get("provider", "") != attempt_cfg.get("provider", "")
                    _logger.warning(
                        "Async LLM stage fallback",
                        extra={
                            "failed_model": attempt_cfg.get("model", ""),
                            "failed_provider": attempt_cfg.get("provider", ""),
                            "next_model": next_cfg.get("model", ""),
                            "next_provider": next_cfg.get("provider", ""),
                            "provider_switch": switched,
                            "error": str(exc),
                        },
                    )
                    await self._emit_progress({
                        "type": "provider_switch",
                        "provider_switch": switched,
                        "failed_model": attempt_cfg.get("model", ""),
                        "failed_provider": attempt_cfg.get("provider", ""),
                        "next_model": next_cfg.get("model", ""),
                        "next_provider": next_cfg.get("provider", ""),
                        "error": str(exc),
                    })
                    continue
                raise Exception("Async LLM failed after fallbacks: " + " | ".join(errors))

    def _llm_response_cache_key(self, cfg: Dict[str, Any], system: str, user: str) -> str:
        cache_cfg = cfg.get("llm_cache") if isinstance(cfg, dict) else {}
        enabled = bool(
            cfg.get("enable_llm_cache")
            or cfg.get("llm_response_cache")
            or (isinstance(cache_cfg, dict) and cache_cfg.get("enabled"))
        )
        if not enabled:
            return ""
        payload = {
            "provider": cfg.get("provider", "openai_compatible"),
            "base_url": cfg.get("base_url", ""),
            "chat_path": cfg.get("chat_path", ""),
            "model": cfg.get("model", "gpt-4o-mini"),
            "temperature": cfg.get("temperature", 0.75),
            "max_tokens": cfg.get("max_tokens", 800),
            "system": system or "",
            "user": user or "",
        }
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()

    def _trim_llm_response_cache(self, cfg: Dict[str, Any]) -> None:
        cache = getattr(self, "_llm_response_cache", None)
        if not cache:
            return
        cache_cfg = cfg.get("llm_cache") if isinstance(cfg, dict) else {}
        max_entries = 128
        if isinstance(cache_cfg, dict):
            try:
                max_entries = int(cache_cfg.get("max_entries", max_entries) or max_entries)
            except (TypeError, ValueError):
                max_entries = 128
        while len(cache) > max_entries:
            oldest = next(iter(cache))
            cache.pop(oldest, None)

    def _fallback_model_configs(self, cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Return normalized fallback model configs (v7.4 P6: policy-driven)."""
        return build_fallback_configs(cfg, self._normalize_model_config)

    @staticmethod
    def _provider_context_cache_enabled(cfg: Dict[str, Any]) -> bool:
        cfg = cfg or {}
        if cfg.get("context_cache_enabled") is False:
            return False
        cache_cfg = cfg.get("context_cache") or cfg.get("prompt_cache") or {}
        if isinstance(cache_cfg, dict) and cache_cfg.get("enabled") is False:
            return False
        context_os_cfg = cfg.get("context_os") or {}
        if isinstance(context_os_cfg, dict) and context_os_cfg.get("cache_enabled") is False:
            return False
        return True

    def _complete_stage(self, stage: str, system: str, user: str) -> str:
        return self._complete_with_config(
            self._model_config_for_stage(stage),
            system,
            user,
            allow_fallback=not self._is_creative_stage(stage),
        )

    def _context_os_prompt_parts(
        self,
        model_stage: str,
        context_stage: str,
        user_message: str,
        context: Dict[str, Any],
        prompts: Dict[str, str],
    ) -> tuple[Dict[str, Any], bool, str, str, Dict[str, Any], Dict[str, Any] | None]:
        """Build prompt parts for Context OS-aware legacy completions."""
        cfg = self._model_config_for_stage(model_stage)
        allow_fallback = not self._is_creative_stage(model_stage)
        if not self._context_os_enabled(context, cfg):
            return cfg, allow_fallback, prompts["system"], prompts["user"], {}, None

        from .context_os import ContextAssembler

        packet = ContextAssembler().build(
            stage=context_stage,
            user_message=user_message,
            context=context,
            model_config=cfg,
        )
        context_system, context_user, context_metadata = packet.to_prompt_parts()
        system = "\n\n".join(
            part for part in [
                prompts.get("system", ""),
                f"【Context OS 静态层】\n{context_system}" if context_system else "",
            ]
            if part
        )
        user = "\n\n".join(
            part for part in [
                prompts.get("user", ""),
                f"【Context OS 动态层】\n{context_user}" if context_user else "",
            ]
            if part
        )
        return cfg, allow_fallback, system, user, {"context_os": context_metadata}, context_metadata.get("cache_hint")

    def _complete_prompt_with_context_os(
        self,
        model_stage: str,
        context_stage: str,
        user_message: str,
        context: Dict[str, Any],
        prompts: Dict[str, str],
    ) -> tuple[str, Dict[str, Any]]:
        """Complete a legacy prompt with an appended Context OS packet."""
        cfg, allow_fallback, system, user, metadata, cache_hint = self._context_os_prompt_parts(
            model_stage, context_stage, user_message, context, prompts
        )
        response = self._complete_with_config(
            cfg, system, user, cache_hint=cache_hint, allow_fallback=allow_fallback
        )
        return response, metadata

    async def _complete_prompt_with_context_os_async(
        self,
        model_stage: str,
        context_stage: str,
        user_message: str,
        context: Dict[str, Any],
        prompts: Dict[str, str],
    ) -> tuple[str, Dict[str, Any]]:
        """Async variant for async task handlers and query paths."""
        cfg, allow_fallback, system, user, metadata, cache_hint = self._context_os_prompt_parts(
            model_stage, context_stage, user_message, context, prompts
        )
        response = await self._async_complete_with_config(
            cfg, system, user, cache_hint=cache_hint, allow_fallback=allow_fallback
        )
        return response, metadata

    def _context_os_enabled(self, context: Dict[str, Any], cfg: Dict[str, Any]) -> bool:
        context_os_cfg = cfg.get("context_os") if isinstance(cfg, dict) else {}
        if isinstance(context_os_cfg, dict) and context_os_cfg.get("enabled") is False:
            return False
        if context.get("context_os_enabled") is False:
            return False
        return bool(
            context.get("context_os_enabled")
            or context.get("work_path")
            or context.get("project_path")
            or isinstance(context_os_cfg, dict)
        )

    def _context_stage_for_intent(self, intent: str) -> str:
        mapping = {
            "generate_worldview": "worldview_generation",
            "worldview": "worldview_generation",
            "update_canon": "update_canon",
            "generate_roles": "roles_generation",
            "modify_roles": "roles_generation",
            "roles": "roles_generation",
            "generate_outline": "outline_generation",
            "split_outline": "outline_generation",
            "outline": "outline_generation",
            "generate_timeline": "timeline_generation",
            "timeline": "timeline_generation",
            "rewrite_text": "rewrite_text",
            "summarize_chapter": "summarize_chapter",
            "check_consistency": "check_consistency",
        }
        return mapping.get(str(intent or ""), "planning")

    def _artifact_cache_key(self, artifact_type: str, chapter_id=None, extra: Any = None) -> str:
        base = {
            "work_id": self.work_id,
            "artifact_type": artifact_type,
            "chapter_id": chapter_id,
            "extra": self._to_jsonable(extra or {}),
            "schema_version": "1.0",
        }
        raw = json.dumps(base, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _get_cached_engine_artifact(self, artifact_type: str, cache_key: str,
                                    chapter_id: int = None) -> Optional[dict]:
        try:
            items = self.world_state_db.get_engine_artifacts(
                self.work_id, artifact_type=artifact_type,
                chapter_id=chapter_id, limit=20,
            )
            for item in items:
                data = item.get("data") or {}
                payload = data.get("payload", data) if isinstance(data, dict) else {}
                if isinstance(payload, dict) and payload.get("cache_key") == cache_key:
                    return payload
        except Exception:
            return None
        return None

    def _simple_llm(self, prompt: str) -> str:
        """简单 LLM 调用包装"""
        return self._llm_fn(
            system="你是一个角色扮演AI，需要根据角色设定做出决策。只返回JSON格式的结果。",
            user=prompt,
        )

    async def _simple_async_llm(self, prompt: str) -> str:
        """Async LLM wrapper for legacy one-prompt helpers."""
        return await self._stage_async_llm_fn("postprocess")(
            "你是一个角色扮演AI，需要根据角色设定做出决策。只返回JSON格式的结果。",
            prompt,
        )
