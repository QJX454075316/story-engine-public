#!/usr/bin/env python3
"""v7.4 P6: unified StreamEvent protocol — no HTTP."""

import asyncio
import unittest

from python_langgraph.llm.streaming.events import (
    StreamEvent,
    StreamEventType,
    StreamNormalizer,
)


async def _text_stream(pieces):
    for p in pieces:
        yield p


async def _failing_stream(pieces, exc):
    for p in pieces:
        yield p
    raise exc


def _collect(agen):
    async def run():
        return [e async for e in agen]
    return asyncio.run(run())


class StreamNormalizerTest(unittest.TestCase):
    def test_text_chunks_become_tokens_then_done(self):
        norm = StreamNormalizer()
        events = _collect(norm.normalize(_text_stream(["a", "b", "c"])))
        self.assertEqual([e.type for e in events[:3]],
                         [StreamEventType.TOKEN] * 3)
        self.assertEqual("".join(e.text for e in events
                                 if e.type == StreamEventType.TOKEN), "abc")
        self.assertEqual(events[-1].type, StreamEventType.DONE)
        self.assertEqual(events[-1].meta["tokens_emitted"], 3)

    def test_empty_chunks_skipped(self):
        norm = StreamNormalizer()
        events = _collect(norm.normalize(_text_stream(["", "x", ""])))
        tokens = [e for e in events if e.type == StreamEventType.TOKEN]
        self.assertEqual(len(tokens), 1)

    def test_stream_failure_yields_error_event(self):
        norm = StreamNormalizer()
        events = _collect(
            norm.normalize(_failing_stream(["a"], RuntimeError("stream broke")))
        )
        self.assertEqual(events[0].type, StreamEventType.TOKEN)
        self.assertEqual(events[-1].type, StreamEventType.ERROR)
        self.assertIn("stream broke", events[-1].error)
        # No DONE after an error.
        self.assertNotIn(StreamEventType.DONE, [e.type for e in events])

    def test_meta_carried_through(self):
        norm = StreamNormalizer()
        events = _collect(
            norm.normalize(_text_stream(["a"]), meta={"provider": "anthropic"})
        )
        self.assertEqual(events[-1].meta["provider"], "anthropic")

    def test_event_to_dict(self):
        self.assertEqual(StreamEvent.token("hi").to_dict()["type"], "token")
        self.assertEqual(StreamEvent.error("e").to_dict()["error"], "e")


if __name__ == "__main__":
    unittest.main()
