#!/usr/bin/env python3
"""v7.4 P6: LlmService facade + provider registry — no HTTP."""

import asyncio
import unittest

from python_langgraph.llm.service import LlmService
from python_langgraph.llm.providers import registry
from python_langgraph.llm.streaming.events import StreamEventType


class _FakeClient:
    """A custom provider client requiring no changes to LlmService/orchestrator."""

    provider_id = "my_custom_provider"

    def complete(self, system, user, **cfg):
        return f"sync:{user}"

    async def acomplete(self, system, user, **cfg):
        return f"async:{user}"

    async def astream(self, system, user, **cfg):
        for ch in ("he", "llo"):
            yield ch


class LlmServiceTest(unittest.TestCase):
    def tearDown(self):
        registry._reset_registry()

    def test_builtin_providers_in_capabilities(self):
        svc = LlmService()
        caps = svc.capabilities()
        self.assertIn("anthropic", caps)
        self.assertIn("gemini", caps)
        self.assertIn("openai_compatible", caps)

    def test_register_new_provider_without_touching_service(self):
        svc = LlmService()
        svc.register_provider("my_custom_provider", _FakeClient())
        self.assertIn("my_custom_provider", svc.capabilities())
        out = svc.complete("s", "hi", provider="my_custom_provider")
        self.assertEqual(out, "sync:hi")

    def test_async_complete_dispatches_to_client(self):
        svc = LlmService()
        svc.register_provider("my_custom_provider", _FakeClient())
        out = asyncio.run(svc.acomplete("s", "yo", provider="my_custom_provider"))
        self.assertEqual(out, "async:yo")

    def test_astream_events_are_unified(self):
        svc = LlmService()
        svc.register_provider("my_custom_provider", _FakeClient())

        async def run():
            return [e async for e in
                    svc.astream_events("s", "u", provider="my_custom_provider")]

        events = asyncio.run(run())
        text = "".join(e.text for e in events if e.type == StreamEventType.TOKEN)
        self.assertEqual(text, "hello")
        self.assertEqual(events[-1].type, StreamEventType.DONE)
        self.assertEqual(events[-1].meta["provider"], "my_custom_provider")

    def test_unknown_provider_falls_back_to_core_client(self):
        client = registry.get_provider_client("some_new_openai_clone")
        self.assertEqual(client.provider_id, "some_new_openai_clone")


if __name__ == "__main__":
    unittest.main()
