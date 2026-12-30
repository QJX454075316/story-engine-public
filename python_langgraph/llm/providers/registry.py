"""Provider client registry (v7.4 P6).

A ProviderClient encapsulates transport for one provider family. The registry
lets a new provider be added by registering a client — callers that go through
LlmService never change, and the orchestrator needs no edits to gain a provider.

The built-in clients delegate to core.llm's existing transport functions (which
dispatch internally by the ``provider`` argument), so this layer is additive and
does not duplicate HTTP/SDK code.
"""

from typing import Any, AsyncIterator, Dict, List, Optional, Protocol


class ProviderClient(Protocol):
    """Transport contract for one provider family."""

    provider_id: str

    def complete(self, system: str, user: str, **cfg: Any) -> str: ...

    async def acomplete(self, system: str, user: str, **cfg: Any) -> str: ...

    def astream(self, system: str, user: str, **cfg: Any) -> AsyncIterator[str]: ...


class CoreLlmClient:
    """Default client delegating to core.llm transport for a given provider."""

    def __init__(self, provider_id: str):
        self.provider_id = provider_id

    def _cfg(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        merged = dict(cfg)
        merged["provider"] = self.provider_id
        return merged

    def complete(self, system: str, user: str, **cfg: Any) -> str:
        from ...core.llm import complete
        return complete(system=system, user=user, **self._cfg(cfg))

    async def acomplete(self, system: str, user: str, **cfg: Any) -> str:
        from ...core.llm import async_complete
        return await async_complete(system=system, user=user, **self._cfg(cfg))

    def astream(self, system: str, user: str, **cfg: Any) -> AsyncIterator[str]:
        from ...core.llm import astream
        return astream(system=system, user=user, **self._cfg(cfg))


# Provider families core.llm knows how to reach.
BUILTIN_PROVIDERS: List[str] = [
    "openai_compatible",
    "local_openai_compatible",
    "qwen_openai_compatible",
    "deepseek_openai_compatible",
    "doubao_openai_compatible",
    "zhipu_openai_compatible",
    "moonshot_openai_compatible",
    "anthropic",
    "gemini",
]

_REGISTRY: Dict[str, ProviderClient] = {}


def register_provider(provider_id: str, client: ProviderClient) -> None:
    _REGISTRY[provider_id] = client


def get_provider_client(provider_id: Optional[str]) -> ProviderClient:
    """Return the registered client, or a default core.llm-backed client."""
    pid = provider_id or "openai_compatible"
    client = _REGISTRY.get(pid)
    if client is not None:
        return client
    return CoreLlmClient(pid)


def registered_providers() -> List[str]:
    """All provider ids reachable through the service (built-ins + registered)."""
    return sorted(set(BUILTIN_PROVIDERS) | set(_REGISTRY.keys()))


def _reset_registry() -> None:
    """Test/ops helper: clear custom registrations."""
    _REGISTRY.clear()
