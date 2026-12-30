"""Outline-to-Canon ingestion helpers."""

from __future__ import annotations

from typing import Any, Dict


class CanonOutlineIngestor:
    """Create Canon nodes and setup tasks from generic outline structures."""

    def __init__(self, canon: Any) -> None:
        self.canon = canon

    def ingest_outline_item(self, item: Dict[str, Any], chapter: int) -> None:
        """Map clue/misdirection/reveal/hook fields to Canon primitives."""
        if not isinstance(item, dict):
            return
        reveal = str(item.get("reveal") or "").strip()
        title = str(item.get("title") or f"第{chapter}章事实").strip()
        summary = str(item.get("summary") or "").strip()
        if not reveal:
            return

        node = self.canon.register_node(
            title=f"{title}：{reveal[:36]}",
            actual_canon=reveal,
            canon_type="plot_fact",
            public_surface=summary[:160],
            chapter=chapter,
            importance=7 if item.get("importance") == "premium" else 5,
            disclosure_window_start=chapter,
            disclosure_window_end=chapter,
            forbidden_before_chapter=max(chapter - 1, 0),
        )
        for key, setup_type in (
            ("clue", "clue"),
            ("misdirection", "misdirection"),
            ("hook", "promise"),
        ):
            content = str(item.get(key) or "").strip()
            if content:
                self.canon.create_setup_task(
                    node.id,
                    content=content,
                    setup_type=setup_type,
                    plant_chapter=chapter,
                    payoff_window_start=chapter,
                    payoff_window_end=max(chapter + 3, chapter),
                )

    def ingest_outline(self, outline: Any) -> int:
        items = outline.get("items", outline) if isinstance(outline, dict) else outline
        if not isinstance(items, list):
            return 0
        before = len(self.canon.nodes)
        for index, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            try:
                chapter = int(item.get("order") or item.get("chapter") or item.get("chapter_number") or index)
            except Exception:
                chapter = index
            self.ingest_outline_item(item, chapter)
        return len(self.canon.nodes) - before
