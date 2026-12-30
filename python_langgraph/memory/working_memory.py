"""
WorkingMemory — V6.0 工作记忆.
Token-based sliding window (max 4000 tokens). No compression, no vectors.
"""

from typing import Dict, List
from collections import deque


class WorkingMemory:
    def __init__(self, max_tokens: int = 4000):
        self.max_tokens = max_tokens; self._chapters: deque = deque()
        self._chars: Dict[str, int] = {}; self._tokens_used: int = 0

    def _estimate_tokens(self, s: str) -> int:
        return len(s) // 2  # rough: ~2 chars/token for Chinese

    def _trim(self):
        while self._tokens_used > self.max_tokens and len(self._chapters) > 1:
            old = self._chapters.popleft()
            self._tokens_used -= self._estimate_tokens(old.get("summary",""))

    def add_chapter(self, ch: int, summary: str = "", events: List[str] = None,
                    characters: List[str] = None):
        s = summary[:200]; self._tokens_used += self._estimate_tokens(s)
        self._chapters.append({"ch":ch,"summary":s,"events":events or []})
        for c in (characters or []): self._chars[c] = self._chars.get(c, 0) + 1
        self._trim()

    def get_recent(self, n: int = 3) -> list:
        return list(self._chapters)[-n:]

    def get_active_chars(self, min_n: int = 2) -> List[str]:
        return [c for c, n in self._chars.items() if n >= min_n]

    def build_context(self) -> str:
        r = self.get_recent(3)
        if not r: return ""
        lines = ["【近期回顾】"]
        for e in r:
            lines.append(f"  第{e['ch']}章: {e['summary'][:120]}")
            if e["events"]: lines.append(f"    关键: {', '.join(e['events'][:3])}")
        active = self.get_active_chars(2)
        if active: lines.append(f"  活跃角色: {', '.join(active[:8])}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"chapters":list(self._chapters),"characters":self._chars}
    @classmethod
    def from_dict(cls, d: dict) -> "WorkingMemory":
        wm = cls(); wm._chapters = deque(d.get("chapters",[]), maxlen=5)
        wm._chars = d.get("characters",{}); return wm
