"""Canon OS merge helpers and conflict queue."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from ..core.storage import read_file_safe, write_file

SCHEMA_VERSION = "1.0"


def canon_conflict_path(work_path: str | Path) -> Path:
    return Path(work_path).expanduser().resolve() / ".novel" / "canon_conflicts.json"


def merge_canon_changes(
    work_path: str | Path,
    base: Dict[str, Any],
    current: Dict[str, Any],
    proposed: Dict[str, Any],
    source: str = "agent",
) -> Dict[str, Any]:
    """Merge proposed Canon changes, queueing fields changed differently by current and proposed."""
    merged = deepcopy(current or {})
    conflicts: List[Dict[str, Any]] = []
    applied = 0
    for path, proposed_value in _flatten(proposed or {}).items():
        base_value = _get_path(base or {}, path)
        current_value = _get_path(current or {}, path)
        if proposed_value == current_value:
            continue
        current_changed = current_value != base_value
        proposed_changed = proposed_value != base_value
        if current_changed and proposed_changed and current_value != proposed_value:
            conflicts.append(_conflict(path, base_value, current_value, proposed_value, source))
            continue
        _set_path(merged, path, proposed_value)
        applied += 1
    if conflicts:
        _append_conflicts(work_path, conflicts)
    return {
        "merged": merged,
        "conflict_count": len(conflicts),
        "applied_count": applied,
        "conflicts": conflicts,
    }


def load_canon_conflicts(work_path: str | Path) -> Dict[str, Any]:
    data = read_file_safe(canon_conflict_path(work_path)) or {}
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("conflicts", [])
    return data


def _append_conflicts(work_path: str | Path, conflicts: List[Dict[str, Any]]) -> None:
    data = load_canon_conflicts(work_path)
    existing = list(data.get("conflicts") or [])
    existing.extend(conflicts)
    data.update({
        "schema_version": SCHEMA_VERSION,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "conflicts": existing,
    })
    write_file(canon_conflict_path(work_path), data)


def _conflict(path: str, base: Any, current: Any, proposed: Any, source: str) -> Dict[str, Any]:
    return {
        "id": f"canon_conflict_{abs(hash((path, str(current), str(proposed))))}",
        "path": path,
        "source": source,
        "status": "pending",
        "base": base,
        "current": current,
        "proposed": proposed,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }


def _flatten(value: Any, prefix: str = "") -> Dict[str, Any]:
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key, item in value.items():
            child = f"{prefix}.{key}" if prefix else str(key)
            out.update(_flatten(item, child))
        return out
    return {prefix: value}


def _parts(path: str) -> List[str]:
    return [part for part in str(path).split(".") if part]


def _get_path(data: Dict[str, Any], path: str) -> Any:
    cur: Any = data
    for part in _parts(path):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _set_path(data: Dict[str, Any], path: str, value: Any) -> None:
    cur: Dict[str, Any] = data
    parts = _parts(path)
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    if parts:
        cur[parts[-1]] = value
