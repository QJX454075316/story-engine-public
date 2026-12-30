"""Text matching helpers for Canon OS.

The matcher is deliberately deterministic.  It extracts small evidence objects
from generated prose so Canon OS can update disclosure state without adding an
extra LLM call.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional


class CanonTextMatcher:
    """Reusable text matcher for canon facts, setup tasks, and leaks."""

    def normalize(self, value: str) -> str:
        return re.sub(r"\s+", "", str(value or "")).lower()

    def candidate_fragments(self, *values: str) -> List[str]:
        fragments: List[str] = []
        for value in values:
            raw = str(value or "").strip()
            if not raw:
                continue
            fragments.append(raw)
            parts = re.split(r"[。！？!?；;，,\n：:\-—（）()《》“”\"'、\s]+", raw)
            for part in parts:
                part = part.strip()
                if len(part) >= 4:
                    fragments.append(part)
            normalized = self.normalize(raw)
            for size in (18, 12, 8):
                if len(normalized) >= size:
                    fragments.append(normalized[:size])
                    step = max(4, size // 2)
                    for start in range(step, max(step, len(normalized) - size + 1), step):
                        fragments.append(normalized[start:start + size])
        seen = set()
        unique: List[str] = []
        for item in fragments:
            key = self.normalize(item)
            if len(key) < 4 or key in seen:
                continue
            seen.add(key)
            unique.append(item)
        return unique

    def match_text_evidence(
        self,
        text: str,
        candidates: Iterable[str],
        min_overlap: float = 0.62,
    ) -> Optional[Dict[str, Any]]:
        normalized_text = self.normalize(text)
        if not normalized_text:
            return None
        best: Optional[Dict[str, Any]] = None
        for candidate in candidates:
            probe = self.normalize(candidate)
            if len(probe) < 4:
                continue
            if probe in normalized_text:
                idx = normalized_text.find(probe)
                return {
                    "probe": candidate,
                    "match_type": "substring",
                    "score": 1.0,
                    "position": idx,
                    "snippet": self.snippet_around(text, str(candidate)),
                }
            if len(probe) >= 8:
                chars = set(probe)
                overlap = len(chars & set(normalized_text)) / max(1, len(chars))
                if overlap >= min_overlap and (best is None or overlap > best["score"]):
                    best = {
                        "probe": candidate,
                        "match_type": "overlap",
                        "score": round(overlap, 3),
                        "position": -1,
                        "snippet": self.best_overlap_snippet(text, probe),
                    }
        return best

    def best_overlap_snippet(self, text: str, normalized_probe: str) -> str:
        probe_chars = set(self.normalize(normalized_probe))
        if not text or not probe_chars:
            return ""
        best_segment = ""
        best_score = 0.0
        for segment in re.split(r"[\n。！？!?；;]", text):
            segment = segment.strip()
            if not segment:
                continue
            normalized = self.normalize(segment)
            score = len(probe_chars & set(normalized)) / max(1, len(probe_chars))
            if score > best_score:
                best_score = score
                best_segment = segment
        return best_segment

    def snippet_around(self, text: str, probe: str, radius: int = 48) -> str:
        if not text or not probe:
            return ""
        raw_probe = str(probe)
        idx = text.find(raw_probe)
        if idx < 0:
            short = raw_probe[:8]
            idx = text.find(short) if short else -1
        if idx < 0:
            return ""
        start = max(0, idx - radius)
        end = min(len(text), idx + len(raw_probe) + radius)
        return text[start:end]

    def character_near_evidence(
        self,
        text: str,
        character_name: str,
        evidence: Dict[str, Any],
        radius: int = 96,
    ) -> bool:
        if not text or not character_name or character_name not in text:
            return False
        snippet = str((evidence or {}).get("snippet") or "")
        if snippet and character_name in snippet:
            return True
        probe = str((evidence or {}).get("probe") or "")
        raw_idx = text.find(probe) if probe else -1
        if raw_idx < 0 and probe:
            short = probe[:8]
            raw_idx = text.find(short) if short else -1
        if raw_idx >= 0:
            for match in re.finditer(re.escape(character_name), text):
                if abs(match.start() - raw_idx) <= radius:
                    return True
        normalized_probe = self.normalize(probe)
        if len(normalized_probe) >= 4:
            for para in re.split(r"[\n。！？!?；;]", text):
                if character_name in para and normalized_probe in self.normalize(para):
                    return True
        return False
