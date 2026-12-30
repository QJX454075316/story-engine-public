"""Stage-specific file retrieval for Context OS."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

from .models import ContextLayer


class ContextRetriever:
    """Retrieve only the files a stage is allowed to see."""

    def retrieve(self, stage: str, work_path: str | Path, context: Dict[str, Any] | None = None) -> List[ContextLayer]:
        root = Path(work_path).expanduser()
        context = context or {}
        stage = str(stage or "default")
        if stage == "chapter_writing":
            return self._chapter_writing_layers(root, context)
        if stage == "update_canon":
            return self._canon_layers(root)
        if stage == "worldview_generation":
            return self._worldview_layers(root)
        return self._default_layers(root)

    def _chapter_writing_layers(self, root: Path, context: Dict[str, Any]) -> List[ContextLayer]:
        layers: List[ContextLayer] = []
        outline = self._read_json(root / "outline.json", {})
        timeline = self._read_json(root / "timelines.json", {})
        if outline:
            layers.append(ContextLayer("chapter_outline", self._json_text(outline), priority=2, discardable=False, source="outline.json"))
        if timeline:
            layers.append(ContextLayer("timeline_context", self._json_text(timeline), priority=2, discardable=True, source="timelines.json"))
        recent = self._recent_chapters(
            root / "chapters",
            self._as_int(context.get("chapter_id") or context.get("next_chapter_id") or 0),
            query=str(context.get("user_message") or context.get("retrieval_query") or ""),
        )
        if recent:
            layers.append(ContextLayer("recent_chapters", "\n\n".join(recent), priority=3, discardable=True, source="chapters"))
        canon = self._read_json(root / ".novel" / "canon_os.json", {})
        if canon:
            layers.append(ContextLayer("canon_context", self._json_text(canon)[:3000], priority=2, discardable=True, source=".novel/canon_os.json"))
        world_os = self._read_json(root / ".novel" / "world_os.json", {})
        if world_os:
            layers.append(ContextLayer("world_state", self._json_text(world_os)[:2400], priority=3, discardable=True, source=".novel/world_os.json"))
        layers.extend(self._pinned_layers(root, "chapter_writing", self._as_int(context.get("chapter_id") or 0)))
        return layers

    def _canon_layers(self, root: Path) -> List[ContextLayer]:
        canon = self._read_json(root / ".novel" / "canon_os.json", {})
        return [ContextLayer("canon_os", self._json_text(canon), priority=1, discardable=False, source=".novel/canon_os.json")] if canon else []

    def _worldview_layers(self, root: Path) -> List[ContextLayer]:
        layers: List[ContextLayer] = []
        meta = self._read_json(root / ".novel" / "meta.json", {})
        chars = self._read_json(root / "characters.json", {})
        worldview = self._read_json(root / "worldviews.json", {})
        if meta:
            layers.append(ContextLayer("work_meta", self._json_text(meta), priority=1, discardable=False, source=".novel/meta.json"))
        if chars:
            layers.append(ContextLayer("characters_public", self._json_text(chars), priority=3, discardable=True, source="characters.json"))
        if worldview:
            layers.append(ContextLayer("public_worldview", self._json_text(worldview), priority=2, discardable=True, source="worldviews.json"))
        return layers

    def _default_layers(self, root: Path) -> List[ContextLayer]:
        meta = self._read_json(root / ".novel" / "meta.json", {})
        if not meta:
            return []
        return [ContextLayer("work_meta", self._json_text(meta), priority=2, discardable=True, source=".novel/meta.json")]

    def _recent_chapters(self, chapter_dir: Path, chapter_id: int, query: str = "") -> List[str]:
        if not chapter_dir.exists():
            return []
        items = []
        for path in chapter_dir.glob("*.json"):
            data = self._read_json(path, {})
            if not isinstance(data, dict):
                continue
            order = self._as_int(data.get("order") or data.get("chapter_id") or self._number_from_name(path.name) or 0)
            if chapter_id and order >= chapter_id:
                continue
            title = str(data.get("title") or path.stem)
            content = str(data.get("content") or "")
            text = f"{title}\n{content[:1200]}"
            items.append((order, self._semantic_score(query, text), text))
        if not items:
            return []
        scored = [item for item in items if item[1] > 0]
        if scored:
            picked = sorted(scored, key=lambda item: (item[1], item[0]), reverse=True)[:3]
            picked.sort(key=lambda item: item[0])
            return [text for _, _, text in picked]
        items.sort(key=lambda item: item[0])
        return [text for _, _, text in items[-3:]]

    def _semantic_score(self, query: str, text: str) -> int:
        if not query or not text:
            return 0
        haystack = text.lower()
        return sum(1 for term in self._terms(query) if term and term.lower() in haystack)

    def _pinned_layers(self, root: Path, stage: str, chapter_id: int) -> List[ContextLayer]:
        data = self._read_json(root / ".novel" / "context_os" / "pins.json", {})
        pins = data.get("pins") if isinstance(data, dict) else []
        layers: List[ContextLayer] = []
        for pin in pins or []:
            if not isinstance(pin, dict):
                continue
            stages = list(pin.get("stages") or [])
            if stages and stage not in stages:
                continue
            expires = self._as_int(pin.get("expires_after_chapter") or pin.get("expires_at_chapter") or 0)
            if expires and chapter_id and chapter_id > expires:
                continue
            name = str(pin.get("name") or "manual").strip() or "manual"
            content = str(pin.get("content") or "").strip()
            if not content:
                continue
            layers.append(ContextLayer(
                f"pinned_artifact:{name}",
                content[:3000],
                priority=1,
                discardable=False,
                source=str(pin.get("source") or ".novel/context_os/pins.json"),
            ))
        return layers

    def _terms(self, text: str) -> List[str]:
        raw_terms = re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", str(text or ""))
        terms = set()
        for raw in raw_terms:
            if len(raw) <= 1:
                continue
            terms.add(raw)
            if re.fullmatch(r"[\u4e00-\u9fff]+", raw):
                for size in (2, 3, 4):
                    for index in range(0, max(len(raw) - size + 1, 0)):
                        terms.add(raw[index:index + size])
        return sorted(terms, key=len, reverse=True)

    def _number_from_name(self, name: str) -> int:
        match = re.search(r"(\d+)", name)
        return int(match.group(1)) if match else 0

    def _as_int(self, value: Any) -> int:
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        match = re.search(r"(\d+)", str(value or ""))
        return int(match.group(1)) if match else 0

    def _read_json(self, path: Path, default: Any) -> Any:
        try:
            if not path.exists():
                return default
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _json_text(self, data: Any) -> str:
        return json.dumps(data, ensure_ascii=False, indent=2)
