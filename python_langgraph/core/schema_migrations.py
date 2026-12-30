"""Workspace schema inspection and lightweight migrations."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from .storage import write_file


CURRENT_SCHEMAS = {
    "usage": "1.1",
    "pipeline_checkpoint": "1.1",
    "canon_os": "1.0",
    "agent_os_memory": "1.0",
    "goal_run": "1.0",
    "context_os_snapshot": "1.0",
    "context_pins": "1.0",
    "world_os": "1.0",
    "chapter_quality": "1.0",
    "canon_conflicts": "1.0",
}


@dataclass
class SchemaChange:
    path: str
    schema_type: str
    from_version: str
    to_version: str
    action: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "path": self.path,
            "schema_type": self.schema_type,
            "from_version": self.from_version,
            "to_version": self.to_version,
            "action": self.action,
        }


@dataclass
class SchemaMigrationReport:
    work_path: str
    dry_run: bool = True
    changes: List[SchemaChange] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "work_path": self.work_path,
            "dry_run": self.dry_run,
            "change_count": len(self.changes),
            "issue_count": len(self.issues),
            "changes": [change.to_dict() for change in self.changes],
            "issues": self.issues,
        }


def migrate_work_schemas(work_path: str, dry_run: bool = True) -> Dict[str, Any]:
    root = Path(work_path).expanduser().resolve()
    report = SchemaMigrationReport(work_path=str(root), dry_run=dry_run)
    _migrate_usage(root, report)
    _migrate_checkpoints(root, report)
    _migrate_canon(root, report)
    _migrate_agent_os_memory(root, report)
    _migrate_goal_runs(root, report)
    _migrate_context_os_snapshots(root, report)
    _migrate_world_os(root, report)
    _migrate_chapter_quality(root, report)
    _migrate_canon_conflicts(root, report)
    return report.to_dict()


def format_schema_report(report: Dict[str, Any]) -> str:
    mode = "dry-run" if report.get("dry_run") else "applied"
    lines = [
        f"Schema migration ({mode})",
        f"changes={report.get('change_count', 0)} issues={report.get('issue_count', 0)}",
    ]
    for change in report.get("changes") or []:
        lines.append(
            f"- {change.get('schema_type')} {change.get('from_version')} -> "
            f"{change.get('to_version')}: {change.get('path')}"
        )
    for issue in report.get("issues") or []:
        lines.append(f"- issue: {issue}")
    return "\n".join(lines)


def _migrate_usage(root: Path, report: SchemaMigrationReport) -> None:
    path = root / ".novel" / "usage.json"
    if not path.exists():
        return
    data = _read_json(path, report)
    if not isinstance(data, dict):
        return
    changed = _ensure_schema(path, data, "usage", CURRENT_SCHEMAS["usage"], report)
    if _ensure_cached_counter(data.get("total") or {}):
        changed = True
    for bucket_name in ("providers", "models"):
        bucket = data.get(bucket_name) or {}
        if isinstance(bucket, dict):
            for item in bucket.values():
                if isinstance(item, dict) and _ensure_cached_counter(item):
                    changed = True
    if changed and not report.dry_run:
        write_file(path, data)


def _migrate_checkpoints(root: Path, report: SchemaMigrationReport) -> None:
    folder = root / ".novel" / "pipeline_checkpoints"
    if not folder.exists():
        return
    for path in sorted(folder.glob("chapter_*.json")):
        data = _read_json(path, report)
        if not isinstance(data, dict):
            continue
        changed = _ensure_schema(path, data, "pipeline_checkpoint", CURRENT_SCHEMAS["pipeline_checkpoint"], report)
        if "stage_resume_supported" not in data:
            data["stage_resume_supported"] = bool(data.get("resume_state"))
            changed = True
        if changed and not report.dry_run:
            write_file(path, data)


def _migrate_canon(root: Path, report: SchemaMigrationReport) -> None:
    path = root / ".novel" / "canon_os.json"
    if not path.exists():
        return
    data = _read_json(path, report)
    if not isinstance(data, dict):
        return
    _ensure_schema(path, data, "canon_os", CURRENT_SCHEMAS["canon_os"], report)


def _migrate_agent_os_memory(root: Path, report: SchemaMigrationReport) -> None:
    path = root / ".novel" / "agent_os_memory.json"
    if not path.exists():
        return
    data = _read_json(path, report)
    if not isinstance(data, dict):
        return
    _ensure_schema(path, data, "agent_os_memory", CURRENT_SCHEMAS["agent_os_memory"], report)


def _migrate_goal_runs(root: Path, report: SchemaMigrationReport) -> None:
    folder = root / ".novel" / "goal_runs"
    if not folder.exists():
        return
    for path in sorted(folder.glob("*.json")):
        data = _read_json(path, report)
        if not isinstance(data, dict):
            continue
        _ensure_schema(path, data, "goal_run", CURRENT_SCHEMAS["goal_run"], report)


def _migrate_context_os_snapshots(root: Path, report: SchemaMigrationReport) -> None:
    folder = root / ".novel" / "context_os"
    if not folder.exists():
        return
    for path in sorted(folder.glob("*.json")):
        data = _read_json(path, report)
        if not isinstance(data, dict):
            continue
        schema_type = "context_pins" if path.name == "pins.json" else "context_os_snapshot"
        _ensure_schema(path, data, schema_type, CURRENT_SCHEMAS[schema_type], report)


def _migrate_world_os(root: Path, report: SchemaMigrationReport) -> None:
    path = root / ".novel" / "world_os.json"
    if not path.exists():
        return
    data = _read_json(path, report)
    if not isinstance(data, dict):
        return
    _ensure_schema(path, data, "world_os", CURRENT_SCHEMAS["world_os"], report)


def _migrate_chapter_quality(root: Path, report: SchemaMigrationReport) -> None:
    path = root / ".novel" / "chapter_quality.json"
    if not path.exists():
        return
    data = _read_json(path, report)
    if not isinstance(data, dict):
        return
    _ensure_schema(path, data, "chapter_quality", CURRENT_SCHEMAS["chapter_quality"], report)


def _migrate_canon_conflicts(root: Path, report: SchemaMigrationReport) -> None:
    path = root / ".novel" / "canon_conflicts.json"
    if not path.exists():
        return
    data = _read_json(path, report)
    if not isinstance(data, dict):
        return
    _ensure_schema(path, data, "canon_conflicts", CURRENT_SCHEMAS["canon_conflicts"], report)


def _ensure_schema(
    path: Path,
    data: Dict[str, Any],
    schema_type: str,
    target: str,
    report: SchemaMigrationReport,
) -> bool:
    current = str(data.get("schema_version") or "")
    if current == target:
        return False
    report.changes.append(SchemaChange(
        path=str(path),
        schema_type=schema_type,
        from_version=current or "missing",
        to_version=target,
        action="set_schema_version",
    ))
    if not report.dry_run:
        data["schema_version"] = target
        write_file(path, data)
    return True


def _ensure_cached_counter(data: Dict[str, Any]) -> bool:
    if "cached_input_tokens" in data:
        return False
    data["cached_input_tokens"] = 0
    return True


def _read_json(path: Path, report: SchemaMigrationReport) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        report.issues.append(f"{path}: {exc}")
        return None
