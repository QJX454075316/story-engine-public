"""LlmService facade (v7.4 P6).

The single dependency callers (orchestrator, agents) should take for LLM access.
It resolves a ProviderClient from the registry and exposes one uniform surface:

    complete / acomplete            -> str
    astream                         -> AsyncIterator[str] (raw text chunks)
    astream_events                  -> AsyncIterator[StreamEvent] (unified protocol)
    capabilities                    -> registered provider ids

Adding a provider means registering a client; no LlmService or orchestrator edit.
"""

from typing import Any, AsyncIterator, Dict, List, Optional

from .providers.registry import (
    get_provider_client,
    register_provider,
    registered_providers,
)
from .streaming.events import StreamEvent, StreamNormalizer


class LlmService:
    def __init__(self, normalizer: Optional[StreamNormalizer] = None):
        self._normalizer = normalizer or StreamNormalizer()

    def _provider(self, cfg: Dict[str, Any]) -> str:
        return cfg.get("provider", "openai_compatible")

    def complete(self, system: str, user: str, **cfg: Any) -> str:
        client = get_provider_client(self._provider(cfg))
        return client.complete(system, user, **cfg)

    async def acomplete(self, system: str, user: str, **cfg: Any) -> str:
        client = get_provider_client(self._provider(cfg))
        return await client.acomplete(system, user, **cfg)

    def astream(self, system: str, user: str, **cfg: Any) -> AsyncIterator[str]:
        client = get_provider_client(self._provider(cfg))
        return client.astream(system, user, **cfg)

    async def astream_events(
        self, system: str, user: str, **cfg: Any
    ) -> AsyncIterator[StreamEvent]:
        provider = self._provider(cfg)
        model = cfg.get("model", "")
        chunks = self.astream(system, user, **cfg)
        async for event in self._normalizer.normalize(
            chunks, meta={"provider": provider, "model": model}
        ):
            yield event

    def register_provider(self, provider_id: str, client) -> None:
        register_provider(provider_id, client)

    def capabilities(self) -> List[str]:
        return registered_providers()


_default_service: Optional[LlmService] = None


def get_llm_service() -> LlmService:
    global _default_service
    if _default_service is None:
        _default_service = LlmService()
    return _default_service
