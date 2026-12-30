"""Workspace-level LLM usage accounting for CLI runs."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from ..core.storage import read_file_safe, write_file


USAGE_SCHEMA_VERSION = "1.1"
MAX_RUN_HISTORY = 200


def usage_file_path(work_path: str) -> Path:
    return Path(work_path).expanduser().resolve() / ".novel" / "usage.json"


def empty_usage() -> Dict[str, Any]:
    return {
        "schema_version": USAGE_SCHEMA_VERSION,
        "total": {
            "call_count": 0,
            "total_duration_ms": 0,
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "total_retries": 0,
        },
        "providers": {},
        "models": {},
        "runs": [],
        "updated_at": "",
    }


def load_work_usage(work_path: str) -> Dict[str, Any]:
    data = read_file_safe(usage_file_path(work_path))
    if not isinstance(data, dict):
        return empty_usage()
    usage = empty_usage()
    usage.update(data)
    usage["total"] = _merge_counter_dict(usage["total"], data.get("total") or {})
    usage["providers"] = _merge_bucket_dict(data.get("providers") or {})
    usage["models"] = _merge_bucket_dict(data.get("models") or {})
    usage["runs"] = list(data.get("runs") or [])[-MAX_RUN_HISTORY:]
    return usage


def save_work_usage(work_path: str, usage: Dict[str, Any]) -> None:
    data = deepcopy(usage or empty_usage())
    data["schema_version"] = USAGE_SCHEMA_VERSION
    data["runs"] = list(data.get("runs") or [])[-MAX_RUN_HISTORY:]
    data["updated_at"] = datetime.now().isoformat(timespec="seconds")
    write_file(usage_file_path(work_path), data)


def usage_delta(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    before = before or {}
    after = after or {}
    return {
        "call_count": _safe_int(after.get("call_count")) - _safe_int(before.get("call_count")),
        "total_duration_ms": _safe_int(after.get("total_duration_ms")) - _safe_int(before.get("total_duration_ms")),
        "input_tokens": _safe_int(after.get("input_tokens")) - _safe_int(before.get("input_tokens")),
        "cached_input_tokens": _safe_int(after.get("cached_input_tokens")) - _safe_int(before.get("cached_input_tokens")),
        "output_tokens": _safe_int(after.get("output_tokens")) - _safe_int(before.get("output_tokens")),
        "total_tokens": _safe_int(after.get("total_tokens")) - _safe_int(before.get("total_tokens")),
        "total_retries": _safe_int(after.get("total_retries")) - _safe_int(before.get("total_retries")),
        "providers": _bucket_delta(before.get("providers") or {}, after.get("providers") or {}),
        "models": _bucket_delta(before.get("models") or {}, after.get("models") or {}),
    }


def record_usage_delta(
    work_path: str,
    before: Dict[str, Any],
    after: Dict[str, Any],
    command: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    delta = usage_delta(before, after)
    if not _has_usage(delta):
        return load_work_usage(work_path)

    usage = load_work_usage(work_path)
    _add_counters(usage["total"], delta)
    _add_buckets(usage["providers"], delta.get("providers") or {})
    _add_buckets(usage["models"], delta.get("models") or {})
    usage["runs"].append({
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "command": command,
        "chapter_id": (metadata or {}).get("chapter_id"),
        "generation_mode": (metadata or {}).get("generation_mode"),
        "pipeline_issue_count": (metadata or {}).get("pipeline_issue_count", 0),
        "delta": {
            key: value for key, value in delta.items()
            if key not in {"providers", "models"}
        },
        "providers": delta.get("providers") or {},
        "models": delta.get("models") or {},
    })
    save_work_usage(work_path, usage)
    return usage


def reset_work_usage(work_path: str) -> Dict[str, Any]:
    usage = empty_usage()
    save_work_usage(work_path, usage)
    return usage


def _has_usage(delta: Dict[str, Any]) -> bool:
    return any(_safe_int(delta.get(key)) > 0 for key in (
        "call_count",
        "total_duration_ms",
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "total_tokens",
        "total_retries",
    ))


def _merge_counter_dict(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, int]:
    data = dict(base or {})
    for key, value in (override or {}).items():
        data[key] = _safe_int(value)
    return data


def _merge_bucket_dict(bucket: Dict[str, Any]) -> Dict[str, Dict[str, int]]:
    merged: Dict[str, Dict[str, int]] = {}
    for key, value in (bucket or {}).items():
        if isinstance(value, dict):
            merged[str(key)] = _merge_counter_dict({}, value)
    return merged


def _bucket_delta(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Dict[str, int]]:
    keys = set(before.keys()) | set(after.keys())
    result: Dict[str, Dict[str, int]] = {}
    for key in keys:
        item: Dict[str, int] = {}
        for field in ("call_count", "total_duration_ms", "input_tokens", "cached_input_tokens", "output_tokens", "total_tokens"):
            value = _safe_int((after.get(key) or {}).get(field)) - _safe_int((before.get(key) or {}).get(field))
            if value:
                item[field] = value
        if item:
            result[str(key)] = item
    return result


def _add_counters(target: Dict[str, Any], delta: Dict[str, Any]) -> None:
    for key in ("call_count", "total_duration_ms", "input_tokens", "cached_input_tokens", "output_tokens", "total_tokens", "total_retries"):
        target[key] = _safe_int(target.get(key)) + _safe_int(delta.get(key))


def _add_buckets(target: Dict[str, Dict[str, int]], delta: Dict[str, Dict[str, int]]) -> None:
    for key, item in (delta or {}).items():
        bucket = target.setdefault(str(key), {})
        for field, value in item.items():
            bucket[field] = _safe_int(bucket.get(field)) + _safe_int(value)


def _safe_int(value: Any) -> int:
    try:
        if value in (None, ""):
            return 0
        return int(value)
    except (TypeError, ValueError):
        return 0
