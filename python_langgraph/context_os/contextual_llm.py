"""LLM wrapper that routes calls through Context OS packets."""

from __future__ import annotations

from typing import Any, Dict

from ..core.llm import complete
from .assembler import ContextAssembler
from .models import ContextualLLMResult


def _provider_context_cache_enabled(model_config: Dict[str, Any]) -> bool:
    if model_config.get("context_cache_enabled") is False:
        return False
    cache_cfg = model_config.get("context_cache") or model_config.get("prompt_cache") or {}
    if isinstance(cache_cfg, dict) and cache_cfg.get("enabled") is False:
        return False
    context_os_cfg = model_config.get("context_os") or {}
    if isinstance(context_os_cfg, dict) and context_os_cfg.get("cache_enabled") is False:
        return False
    return True


def complete_with_context(
    stage: str,
    user_message: str,
    context: Dict[str, Any] | None = None,
    model_config: Dict[str, Any] | None = None,
    fallback_system: str = "",
    fallback_user: str = "",
) -> ContextualLLMResult:
    """Assemble Context OS prompt and call the shared LLM client."""
    context = context or {}
    model_config = model_config or {}
    packet = ContextAssembler().build(stage, user_message, context, model_config)
    system, user, metadata = packet.to_prompt_parts()
    system = system or fallback_system
    user = user or fallback_user or user_message
    text = complete(
        system=system,
        user=user,
        provider=model_config.get("provider", "openai_compatible"),
        api_key=model_config.get("api_key", ""),
        base_url=model_config.get("base_url", ""),
        model=model_config.get("model", ""),
        chat_path=model_config.get("chat_path", ""),
        temperature=float(model_config.get("temperature", 0.75) or 0.75),
        max_tokens=int(model_config.get("max_tokens", 800) or 800),
        proxy=model_config.get("proxy", ""),
        timeout=int(model_config.get("timeout", 60) or 60),
        cache_hint=metadata.get("cache_hint") if _provider_context_cache_enabled(model_config) else None,
    )
    return ContextualLLMResult(text=text, metadata=metadata, packet=packet)
