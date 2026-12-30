"""Goal and conversation history compaction for Context OS."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from .models import HistorySummary, estimate_tokens


class HistoryCompactor:
    """Compress recent goal checkpoints into a small working summary."""

    def __init__(self, max_chars: int = 1200):
        self.max_chars = max_chars

    @staticmethod
    def summary_path(work_path: str | Path) -> Path:
        return Path(work_path).expanduser() / ".novel" / "context_os" / "history_summary.json"

    def compact(self, work_path: str | Path) -> HistorySummary:
        root = Path(work_path).expanduser()
        goal_dir = root / ".novel" / "goal_runs"
        if not goal_dir.exists():
            return HistorySummary()
        files = sorted(goal_dir.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
        lines: List[str] = []
        source_files: List[str] = []
        for path in files[:5]:
            data = self._read_json(path, {})
            if not isinstance(data, dict):
                continue
            source_files.append(str(path))
            request = data.get("goal_request") or {}
            constraints = request.get("constraints") or []
            forbidden = request.get("forbidden_actions") or []
            line = (
                f"{path.name}: status={data.get('status', '')}; "
                f"goal={data.get('user_message', '')}; "
                f"current={data.get('current_step', '')}; "
                f"failed={data.get('failed_step', '')}; "
                f"error={data.get('last_error', '')}; "
                f"constraints={','.join(str(item) for item in constraints)}; "
                f"forbidden={','.join(str(item) for item in forbidden)}"
            )
            lines.append(line)
        text = "\n".join(lines)
        if len(text) > self.max_chars:
            text = text[: self.max_chars].rstrip() + "\n[...history truncated...]"
        return HistorySummary(summary_text=text, estimated_tokens=estimate_tokens(text), source_files=source_files)

    def compact_and_save(self, work_path: str | Path) -> HistorySummary:
        summary = self.compact(work_path)
        path = self.summary_path(work_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "1.0",
            "summary_text": summary.summary_text,
            "estimated_tokens": summary.estimated_tokens,
            "source_files": list(summary.source_files),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary

    def _read_json(self, path: Path, default: Any) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
