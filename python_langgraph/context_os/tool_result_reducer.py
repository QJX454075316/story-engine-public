"""Reduce noisy tool outputs before reinjecting them into prompts."""

from __future__ import annotations

import json
from typing import Any, Dict, List

from .models import ContextLayer


class ToolResultReducer:
    """Keep failures and decisions while dropping large raw payloads."""

    def __init__(self, max_chars: int = 1200):
        self.max_chars = max_chars

    def reduce(self, result: Any) -> ContextLayer:
        data = result if isinstance(result, dict) else getattr(result, "to_dict", lambda: {"result": str(result)})()
        if not isinstance(data, dict):
            data = {"result": str(data)}
        compact: Dict[str, Any] = {}
        for key in ("status", "success", "intent", "failed_step", "last_error", "error", "current_step"):
            if key in data and data.get(key) not in (None, "", []):
                compact[key] = data.get(key)
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        issues = metadata.get("pipeline_issues") or data.get("issues") or []
        if issues:
            compact["issues"] = self._issue_summary(issues)
        output = data.get("output") if isinstance(data.get("output"), dict) else {}
        for key in ("word_count", "chapter_id", "generation_mode"):
            if key in output:
                compact[key] = output.get(key)
        text = json.dumps(compact, ensure_ascii=False, indent=2)
        if len(text) > self.max_chars:
            text = text[: self.max_chars].rstrip() + "\n[...tool result truncated...]"
        return ContextLayer(
            name="recent_tool_results",
            content=text,
            priority=4,
            stable=False,
            discardable=True,
            source="tool_result_reducer",
        )

    def _issue_summary(self, issues: Any) -> List[Dict[str, Any]]:
        result = []
        for issue in issues[:8] if isinstance(issues, list) else []:
            if not isinstance(issue, dict):
                result.append({"message": str(issue)})
                continue
            result.append({
                "code": issue.get("code", ""),
                "severity": issue.get("severity", ""),
                "message": issue.get("message", ""),
            })
        return result
