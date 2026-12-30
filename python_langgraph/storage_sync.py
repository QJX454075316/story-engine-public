"""Storage source-of-truth reconciliation (v7.4 P5).

Declares which store owns each kind of data and provides tooling to detect and
repair drift between them:

    | data                         | authority                | derived / cache        |
    |------------------------------|--------------------------|------------------------|
    | chapter text / title / order | workspace chapters/*.json| SQLite chapter_records |
    | roles/worldview/timeline/... | workspace JSON           | SQLite doc snapshots   |
    | runtime engine artifacts     | SQLite                   | —                      |
    | vector memory                | ChromaDB                 | rebuildable            |

The workspace JSON files are the authoritative user-visible novel; SQLite
chapter_records is a derived index. ``sync_check`` reports differences, and
``sync_repair_chapters`` rebuilds the SQLite index from the workspace JSON via
the idempotent ``upsert_chapter_record``. Missing ChromaDB never blocks — it is
reported as rebuildable.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1.0"
MANIFEST_NAME = "sync_manifest.json"


# ------------------------------------------------------------------
# Workspace / DB readers
# ------------------------------------------------------------------

def read_work_id(work_path: str) -> str:
    """Return the work id recorded in ``.novel/meta.json`` (or "")."""
    meta_path = Path(work_path) / ".novel" / "meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return str(meta.get("id") or "")
    except (OSError, ValueError):
        return ""


def _chapter_order(chapter: Dict[str, Any], stem: str, fallback: int) -> int:
    for key in ("order", "chapter_order", "chapterIndex", "chapter_id"):
        value = chapter.get(key)
        if value in (None, ""):
            continue
        text = str(value).strip()
        if text.isdigit():
            return int(text)
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits:
            return int(digits)
    lead = ""
    for ch in stem:
        if ch.isdigit():
            lead += ch
        else:
            break
    return int(lead) if lead else fallback


@dataclass
class WorkspaceChapter:
    order: int
    title: str
    file_name: str
    word_count: int
    summary: str
    content_preview: str


def load_workspace_chapters(work_path: str) -> List[WorkspaceChapter]:
    """Load chapters from ``chapters/*.json`` (authoritative source)."""
    chapters_dir = Path(work_path) / "chapters"
    if not chapters_dir.exists():
        return []

    out: List[WorkspaceChapter] = []
    for index, path in enumerate(sorted(chapters_dir.glob("*.json")), start=1):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        content = str(data.get("content") or data.get("raw_response") or "").strip()
        if not content:
            continue
        order = _chapter_order(data, path.stem, index)
        title = str(data.get("title") or f"第{order}章").strip()
        out.append(WorkspaceChapter(
            order=order,
            title=title,
            file_name=path.name,
            word_count=len(content),
            summary=str(data.get("summary") or ""),
            content_preview=content[:200],
        ))
    out.sort(key=lambda c: (c.order, c.file_name))
    return out


def load_db_chapter_orders(db, work_id: str) -> Dict[int, List[dict]]:
    """Return DB chapter_records grouped by chapter_order for the work."""
    grouped: Dict[int, List[dict]] = {}
    if not work_id:
        return grouped
    # get_chapters caps at `limit`; pass a generous ceiling.
    rows = db.get_chapters(work_id, limit=100000)
    for row in rows:
        order = int(row.get("chapter_order") or 0)
        grouped.setdefault(order, []).append(row)
    return grouped


# ------------------------------------------------------------------
# Chroma probe (best-effort, never blocks)
# ------------------------------------------------------------------

def probe_chroma() -> Dict[str, Any]:
    """Best-effort ChromaDB availability probe. Missing Chroma is not an error."""
    try:
        import chromadb  # noqa: F401
        return {"available": True, "note": ""}
    except Exception:
        return {
            "available": False,
            "note": "ChromaDB 不可用；向量记忆可由章节/事件重建，不阻塞章节读取。",
        }


# ------------------------------------------------------------------
# Reports
# ------------------------------------------------------------------

@dataclass
class SyncReport:
    work_id: str
    workspace_chapters: int = 0
    db_chapter_records: int = 0
    missing_in_db: List[int] = field(default_factory=list)
    missing_in_workspace: List[int] = field(default_factory=list)
    duplicate_db_orders: List[int] = field(default_factory=list)
    title_mismatches: List[int] = field(default_factory=list)
    chroma_available: bool = True
    chroma_note: str = ""
    workspace_revision: str = ""
    sqlite_revision: str = ""

    @property
    def in_sync(self) -> bool:
        return not (
            self.missing_in_db
            or self.missing_in_workspace
            or self.duplicate_db_orders
            or self.title_mismatches
        )

    def to_dict(self) -> dict:
        return {
            "work_id": self.work_id,
            "workspace_chapters": self.workspace_chapters,
            "db_chapter_records": self.db_chapter_records,
            "missing_in_db": self.missing_in_db,
            "missing_in_workspace": self.missing_in_workspace,
            "duplicate_db_orders": self.duplicate_db_orders,
            "title_mismatches": self.title_mismatches,
            "chroma_available": self.chroma_available,
            "chroma_note": self.chroma_note,
            "in_sync": self.in_sync,
        }


@dataclass
class RepairResult:
    work_id: str
    created: int = 0
    updated: int = 0
    skipped: int = 0
    pruned: int = 0
    memories_deleted: int = 0
    details: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "work_id": self.work_id,
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "pruned": self.pruned,
            "memories_deleted": self.memories_deleted,
            "details": self.details,
        }


def _revision(items: List[Any]) -> str:
    digest = hashlib.sha1()
    for item in items:
        digest.update(str(item).encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()[:16]


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

def sync_check(work_path: str, db=None) -> SyncReport:
    """Compare workspace chapters/*.json against SQLite chapter_records."""
    work_id = read_work_id(work_path)
    ws = load_workspace_chapters(work_path)
    ws_by_order = {c.order: c for c in ws}

    if db is None:
        from .world.world_state_db import WorldStateDB
        db = WorldStateDB()

    db_grouped = load_db_chapter_orders(db, work_id)

    chroma = probe_chroma()
    report = SyncReport(
        work_id=work_id,
        workspace_chapters=len(ws),
        db_chapter_records=sum(len(rows) for rows in db_grouped.values()),
        chroma_available=chroma["available"],
        chroma_note=chroma["note"],
    )

    for order, chap in ws_by_order.items():
        rows = db_grouped.get(order)
        if not rows:
            report.missing_in_db.append(order)
        else:
            if len(rows) > 1:
                report.duplicate_db_orders.append(order)
            db_title = str(rows[0].get("title") or "").strip()
            if db_title and db_title != chap.title:
                report.title_mismatches.append(order)

    for order in db_grouped:
        if order not in ws_by_order and order > 0:
            report.missing_in_workspace.append(order)

    report.missing_in_db.sort()
    report.missing_in_workspace.sort()
    report.duplicate_db_orders.sort()
    report.title_mismatches.sort()

    report.workspace_revision = _revision(
        [(c.order, c.title, c.word_count) for c in ws]
    )
    report.sqlite_revision = _revision(
        sorted(
            (o, rows[0].get("title"), rows[0].get("word_count"))
            for o, rows in db_grouped.items()
        )
    )
    return report


def sync_repair_chapters(
    work_path: str,
    db=None,
    prune: bool = False,
    removed_chapter_ids: Optional[List[str]] = None,
    memory=None,
) -> RepairResult:
    """Rebuild SQLite chapter_records from workspace chapters/*.json.

    Idempotent: uses ``upsert_chapter_record`` keyed on (work_id, chapter_order),
    so re-running never creates duplicate rows.

    Args:
        prune: also drop DB rows whose order the workspace no longer has. Needed
            after a chapter deletion or a version rollback — both renumber the
            chapters, and a stale tail row would shift every later chapter by one.
        removed_chapter_ids: chapter ids whose vector memories should be dropped.
            Best-effort: a missing/broken ChromaDB never fails the repair.
    """
    work_id = read_work_id(work_path)
    result = RepairResult(work_id=work_id)
    if not work_id:
        result.details.append("meta.json 缺少 work id，无法修复")
        return result

    ws = load_workspace_chapters(work_path)
    if db is None:
        from .world.world_state_db import WorldStateDB
        db = WorldStateDB()

    before = load_db_chapter_orders(db, work_id)
    for chap in ws:
        if chap.order <= 0:
            result.skipped += 1
            result.details.append(f"跳过无序号章节：{chap.file_name}")
            continue
        existed = chap.order in before
        db.upsert_chapter_record(
            work_id=work_id,
            title=chap.title,
            summary=chap.summary,
            word_count=chap.word_count,
            content_preview=chap.content_preview,
            chapter_order=chap.order,
        )
        if existed:
            result.updated += 1
        else:
            result.created += 1

    if prune:
        result.pruned = db.prune_chapter_records(
            work_id, [c.order for c in ws if c.order > 0]
        )
        if result.pruned:
            result.details.append(f"清理过期 SQLite 章节记录：{result.pruned} 条")

    if removed_chapter_ids:
        result.memories_deleted = _delete_chapter_memories(
            work_id, removed_chapter_ids, memory, result
        )

    return result


def _delete_chapter_memories(
    work_id: str,
    chapter_ids: List[str],
    memory,
    result: RepairResult,
) -> int:
    """Best-effort vector-memory cleanup for deleted chapters."""
    try:
        if memory is None:
            from .memory.memory import get_memory_system
            memory = get_memory_system()
        deleted = 0
        for chapter_id in chapter_ids:
            if chapter_id:
                deleted += memory.delete_by_chapter(work_id, str(chapter_id))
        if deleted:
            result.details.append(f"清理章节向量记忆：{deleted} 条")
        return deleted
    except Exception as exc:  # Chroma 不可用不应阻塞章节删除
        result.details.append(f"向量记忆清理跳过（{exc}）")
        return 0


# ------------------------------------------------------------------
# Manifest
# ------------------------------------------------------------------

def _manifest_path(work_path: str) -> Path:
    return Path(work_path) / ".novel" / MANIFEST_NAME


def write_manifest(work_path: str, report: SyncReport) -> Path:
    """Persist ``.novel/sync_manifest.json`` from a sync report."""
    chroma = probe_chroma()
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "last_sync_at": datetime.now().isoformat(),
        "workspace_revision": report.workspace_revision,
        "sqlite_revision": report.sqlite_revision,
        "chroma_revision": "available" if chroma["available"] else "unavailable",
    }
    path = _manifest_path(work_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp.replace(path)
    return path


def read_manifest(work_path: str) -> Optional[dict]:
    try:
        return json.loads(_manifest_path(work_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run_sync_repair(
    work_path: str,
    prune: bool = True,
    removed_chapter_ids: Optional[List[str]] = None,
    db=None,
    memory=None,
) -> dict:
    """Reconcile the derived stores against the workspace and refresh the manifest.

    Single entry point for the mutations that renumber chapters — deleting a
    chapter and rolling back to a version snapshot both leave the SQLite index
    (and, for deletions, the vector memories) pointing at chapters that no longer
    exist. Both callers reach this through ``POST /api/storage/sync-repair``.
    """
    if db is None:
        from .world.world_state_db import WorldStateDB
        db = WorldStateDB()

    repair = sync_repair_chapters(
        work_path,
        db=db,
        prune=prune,
        removed_chapter_ids=removed_chapter_ids,
        memory=memory,
    )
    report = sync_check(work_path, db=db)
    try:
        write_manifest(work_path, report)
    except OSError as exc:
        repair.details.append(f"manifest 写入失败（{exc}）")

    return {
        "status": "ok",
        "repair": repair.to_dict(),
        "report": report.to_dict(),
    }


def format_report(report: SyncReport) -> str:
    """Render a human-readable sync report for the CLI."""
    lines = [
        f"作品：{report.work_id or '(未知)'}",
        f"workspace 章节：{report.workspace_chapters}  "
        f"SQLite 记录：{report.db_chapter_records}",
    ]
    if report.in_sync:
        lines.append("✓ workspace 与 SQLite 章节索引一致")
    else:
        if report.missing_in_db:
            lines.append(f"⚠ SQLite 缺失章节序号：{report.missing_in_db}")
        if report.missing_in_workspace:
            lines.append(f"⚠ SQLite 有但 workspace 缺失：{report.missing_in_workspace}")
        if report.duplicate_db_orders:
            lines.append(f"⚠ SQLite 重复记录序号：{report.duplicate_db_orders}")
        if report.title_mismatches:
            lines.append(f"⚠ 标题不一致序号：{report.title_mismatches}")
        lines.append("提示：运行 `canon sync-repair --chapters` 从章节 JSON 修复 SQLite")
    if not report.chroma_available:
        lines.append(f"ℹ {report.chroma_note}")
    return "\n".join(lines)
