"""Cross-provider fallback policy (v7.4 P6).

Pure functions extracted from orchestrator_llm.py so the "which backup configs,
and may a creative stage fall back at all" decision is testable without an
orchestrator or real HTTP.
"""

from typing import Any, Callable, Dict, List

# Stages that produce reader-facing prose. Cross-provider fallback is suppressed
# for these: a backup model would drift the voice, so a creative step should
# rather fail and retry on its primary provider.
CREATIVE_STAGES = frozenset({"writer", "scene", "scene_director", "rewrite"})

_FALLBACK_KEYS = ("fallback_models", "model_fallbacks", "fallback_model", "fallback_provider")


def is_creative_stage(stage: str) -> bool:
    return (stage or "").strip().lower() in CREATIVE_STAGES


def build_fallback_configs(
    cfg: Dict[str, Any],
    normalize: Callable[[Dict[str, Any]], Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Return normalized fallback model configs from flexible config forms.

    ``normalize`` maps a raw config to a canonical one (injected so this stays
    decoupled from AgentOrchestrator). Model-level fallbacks come first, then
    provider-level backups; duplicates (same provider+model) are dropped.
    """
    fallback_value = (
        cfg.get("fallback_models")
        or cfg.get("model_fallbacks")
        or cfg.get("fallback_model")
        or []
    )
    if isinstance(fallback_value, (str, dict)):
        fallback_items = [fallback_value]
    elif isinstance(fallback_value, list):
        fallback_items = fallback_value
    else:
        fallback_items = []

    provider_value = cfg.get("fallback_provider") or []
    if isinstance(provider_value, dict):
        provider_items = [provider_value]
    elif isinstance(provider_value, list):
        provider_items = provider_value
    else:
        provider_items = []

    result: List[Dict[str, Any]] = []
    seen = {(cfg.get("provider", ""), cfg.get("model", ""))}

    for item in fallback_items:
        fallback_cfg = dict(cfg)
        for key in _FALLBACK_KEYS:
            fallback_cfg.pop(key, None)
        if isinstance(item, str):
            fallback_cfg["model"] = item
        elif isinstance(item, dict):
            fallback_cfg.update(item)
        else:
            continue
        fallback_cfg = normalize(fallback_cfg)
        identity = (fallback_cfg.get("provider", ""), fallback_cfg.get("model", ""))
        if identity in seen:
            continue
        seen.add(identity)
        result.append(fallback_cfg)

    for item in provider_items:
        if not isinstance(item, dict):
            continue
        fallback_cfg = dict(cfg)
        for key in _FALLBACK_KEYS:
            fallback_cfg.pop(key, None)
        fallback_cfg.update(item)
        fallback_cfg = normalize(fallback_cfg)
        identity = (fallback_cfg.get("provider", ""), fallback_cfg.get("model", ""))
        if identity in seen:
            continue
        seen.add(identity)
        result.append(fallback_cfg)

    return result
