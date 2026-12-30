"""Long-term memory loading for Context OS."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from .models import LongTermMemory


class LongTermMemoryInjector:
    """Load persistent project preferences and compact Canon OS summary."""

    def load(self, work_path: str | Path) -> LongTermMemory:
        root = Path(work_path).expanduser()
        preferences = self._read_json(root / "writing_preferences.json", {})
        canon = self._read_json(root / ".novel" / "canon_os.json", {})
        return LongTermMemory(
            user_preferences=self._preference_text(preferences),
            project_constraints=self._constraint_text(preferences),
            canon_summary=self._canon_summary(canon),
            forbidden_actions=[str(item) for item in preferences.get("forbidden") or []] if isinstance(preferences, dict) else [],
        )

    def _preference_text(self, data: Dict[str, Any]) -> str:
        if not isinstance(data, dict):
            return ""
        values: List[str] = []
        for key in ("style", "tone", "language", "pacing"):
            if data.get(key):
                values.append(str(data.get(key)))
        return "；".join(values)

    def _constraint_text(self, data: Dict[str, Any]) -> str:
        if not isinstance(data, dict):
            return ""
        values: List[str] = []
        for key in ("constraints", "must_keep"):
            raw = data.get(key)
            if isinstance(raw, list):
                values.extend(str(item) for item in raw)
            elif raw:
                values.append(str(raw))
        return "；".join(values)

    def _canon_summary(self, data: Dict[str, Any]) -> str:
        if not isinstance(data, dict):
            return ""
        nodes = data.get("truth_nodes") or data.get("truths") or []
        parts = []
        for node in nodes[:8]:
            if not isinstance(node, dict):
                continue
            node_id = str(node.get("id") or node.get("truth_id") or "").strip()
            title = str(node.get("title") or node.get("name") or "").strip()
            truth = str(node.get("actual_truth") or node.get("summary") or "").strip()
            label = node_id or title
            if not label:
                continue
            parts.append(f"{label}: {title} {truth}".strip())
        summary = " | ".join(parts)
        return summary[:480]

    def _read_json(self, path: Path, default: Any) -> Any:
        try:
            if not path.exists():
                return default
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if data is not None else default
        except Exception:
            return default
