"""Unified streaming protocol (v7.4 P6).

All three provider families (OpenAI-compatible, Anthropic, Gemini) already yield
plain text chunks from core.llm.astream. StreamNormalizer wraps any such text
generator into a single typed event protocol so callers handle one shape:

    StreamEvent(type=TOKEN, text="...")   # incremental prose
    StreamEvent(type=DONE,  meta={...})   # terminal, once
    StreamEvent(type=ERROR, error="...")  # transport/stream failure
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Dict, Optional


class StreamEventType(str, Enum):
    TOKEN = "token"
    DONE = "done"
    ERROR = "error"


@dataclass
class StreamEvent:
    type: StreamEventType
    text: str = ""
    error: str = ""
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "type": self.type.value,
            "text": self.text,
            "error": self.error,
            "meta": self.meta,
        }

    @classmethod
    def token(cls, text: str) -> "StreamEvent":
        return cls(type=StreamEventType.TOKEN, text=text)

    @classmethod
    def done(cls, meta: Optional[Dict[str, Any]] = None) -> "StreamEvent":
        return cls(type=StreamEventType.DONE, meta=meta or {})

    @classmethod
    def error(cls, message: str) -> "StreamEvent":
        return cls(type=StreamEventType.ERROR, error=message)


class StreamNormalizer:
    """Turn a raw text-chunk async generator into a StreamEvent stream."""

    async def normalize(
        self,
        chunks: AsyncIterator[str],
        meta: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[StreamEvent]:
        emitted = 0
        try:
            async for piece in chunks:
                if piece:
                    emitted += 1
                    yield StreamEvent.token(piece)
        except Exception as exc:  # transport/stream failure -> typed error event
            yield StreamEvent.error(f"{type(exc).__name__}: {exc}")
            return
        done_meta = dict(meta or {})
        done_meta.setdefault("tokens_emitted", emitted)
        yield StreamEvent.done(done_meta)
