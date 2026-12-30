"""
SuspenseEngine compatibility adapter.

Canon OS owns truth/reveal/clue lifecycle. This module now focuses on reader
questions while preserving the old SuspenseEngine API for legacy callers.
"""

import uuid
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class SuspenseItem:
    suspense_id: str
    question: str
    created_chapter: int
    urgency: int = 5                # 1-10
    expected_resolution_start: int = 0
    expected_resolution_end: int = 0
    status: str = "open"
    related_facts: List[str] = field(default_factory=list)
    related_characters: List[str] = field(default_factory=list)
    resolution_summary: str = ""
    resolved_chapter: int = 0
    created_at: str = ""
    resolved_at: str = ""
    # V3.2
    suspense_type: str = "mystery"
    reveal_progress: float = 0.0
    foreshadow_refs: List[str] = field(default_factory=list)
    conflict_refs: List[str] = field(default_factory=list)
    clues: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "suspense_id": self.suspense_id, "question": self.question,
            "created_chapter": self.created_chapter, "urgency": self.urgency,
            "expected_resolution_start": self.expected_resolution_start,
            "expected_resolution_end": self.expected_resolution_end,
            "status": self.status,
            "related_facts": self.related_facts,
            "related_characters": self.related_characters,
            "resolution_summary": self.resolution_summary,
            "resolved_chapter": self.resolved_chapter,
            "created_at": self.created_at or datetime.now().isoformat(),
            "resolved_at": self.resolved_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "SuspenseItem":
        return cls(
            suspense_id=d.get("suspense_id", ""), question=d.get("question", ""),
            created_chapter=d.get("created_chapter", 0), urgency=d.get("urgency", 5),
            expected_resolution_start=d.get("expected_resolution_start", 0),
            expected_resolution_end=d.get("expected_resolution_end", 0),
            status=d.get("status", "open"),
            related_facts=d.get("related_facts", []),
            related_characters=d.get("related_characters", []),
            resolution_summary=d.get("resolution_summary", ""),
            resolved_chapter=d.get("resolved_chapter", 0),
            created_at=d.get("created_at", ""),
            resolved_at=d.get("resolved_at", ""),
        )


DEFAULT_RESOLUTION_WINDOW = 5
DEFAULT_MAX_WINDOW = 10


class SuspenseEngine:
    """Reader question manager with optional CanonOS backing."""

    def __init__(self, db=None, work_path: str = "", canon=None):
        self._db = db
        self._items: Dict[str, SuspenseItem] = {}
        self.work_path = work_path
        self.canon = canon
        self._canon_state_mtime_ns = None
        if self.canon is None and work_path:
            try:
                from .canon_os import CanonOS
                self.canon = CanonOS.load(work_path)
                self._remember_canon_mtime()
            except Exception:
                self.canon = None
        self._hydrate_from_canon()

    def _hydrate_from_canon(self) -> None:
        if not self.canon:
            return
        refreshed: Dict[str, SuspenseItem] = {}
        for qid, question in getattr(self.canon, "reader_questions", {}).items():
            previous = self._items.get(qid)
            item = SuspenseItem(
                suspense_id=qid,
                question=question.question,
                created_chapter=question.opened_chapter,
                urgency=question.urgency,
                expected_resolution_start=question.expected_answer_start,
                expected_resolution_end=question.expected_answer_end,
                status="resolved" if question.status == "answered" else question.status,
                related_facts=[question.canon_id] if question.canon_id else [],
                resolution_summary=question.answer_summary,
                resolved_chapter=question.answered_chapter,
                created_at=question.created_at,
                resolved_at=question.updated_at if question.status == "answered" else "",
            )
            if previous:
                item.related_characters = previous.related_characters
                item.suspense_type = previous.suspense_type
                item.reveal_progress = previous.reveal_progress
                item.foreshadow_refs = previous.foreshadow_refs
                item.conflict_refs = previous.conflict_refs
                item.clues = previous.clues
            refreshed[qid] = item
        self._items = refreshed

    def _refresh_from_canon(self) -> None:
        if self.work_path:
            try:
                from .canon_os import CanonOS
                current_mtime = self._read_canon_mtime()
                if current_mtime is not None and current_mtime == self._canon_state_mtime_ns:
                    return
                self.canon = CanonOS.load(self.work_path)
                self._canon_state_mtime_ns = current_mtime
            except Exception:
                pass
        self._hydrate_from_canon()

    def _read_canon_mtime(self):
        if not self.work_path:
            return None
        try:
            from .canon_os import CanonOS
            path = CanonOS.state_path(self.work_path)
            if path and path.exists():
                return path.stat().st_mtime_ns
        except Exception:
            return None
        return None

    def _remember_canon_mtime(self) -> None:
        self._canon_state_mtime_ns = self._read_canon_mtime()

    def _save_canon(self) -> None:
        if self.canon and self.work_path:
            try:
                self.canon.save(self.work_path)
                self._remember_canon_mtime()
            except Exception:
                pass

    def register_suspense(
        self, question: str, created_chapter: int,
        expected_resolution_start: int = 0, expected_resolution_end: int = 0,
        urgency: int = 5, related_facts: List[str] = None,
        related_characters: List[str] = None,
    ) -> str:
        if not expected_resolution_start:
            expected_resolution_start = created_chapter + DEFAULT_RESOLUTION_WINDOW
        if not expected_resolution_end:
            expected_resolution_end = created_chapter + DEFAULT_MAX_WINDOW
        if self.canon:
            q = self.canon.register_reader_question(
                question=question,
                opened_chapter=created_chapter,
                canon_id=(related_facts or [""])[0] if related_facts else "",
                expected_answer_start=expected_resolution_start,
                expected_answer_end=expected_resolution_end,
                urgency=urgency,
            )
            sid = q.id
        else:
            sid = f"susp_{uuid.uuid4().hex[:8]}"
        item = SuspenseItem(
            suspense_id=sid, question=question, created_chapter=created_chapter,
            urgency=urgency,
            expected_resolution_start=expected_resolution_start,
            expected_resolution_end=expected_resolution_end,
            related_facts=related_facts or [],
            related_characters=related_characters or [],
            created_at=datetime.now().isoformat(),
        )
        self._items[sid] = item
        self._save_canon()
        return sid

    def get_open_suspense(self) -> List[SuspenseItem]:
        self._refresh_from_canon()
        return [i for i in self._items.values() if i.status == "open"]

    def get_due_suspense(self, current_chapter: int) -> List[SuspenseItem]:
        self._refresh_from_canon()
        return [
            i for i in self._items.values()
            if i.status == "open"
            and i.expected_resolution_start <= current_chapter
            and i.expected_resolution_end >= current_chapter
        ]

    def get_overdue_suspense(self, current_chapter: int) -> List[SuspenseItem]:
        self._refresh_from_canon()
        return [
            i for i in self._items.values()
            if i.status == "open"
            and i.expected_resolution_end < current_chapter
        ]

    def resolve_suspense(
        self, suspense_id: str, chapter_id: int, summary: str = "",
    ) -> bool:
        self._refresh_from_canon()
        if suspense_id not in self._items:
            return False
        item = self._items[suspense_id]
        item.status = "resolved"
        item.resolved_chapter = chapter_id
        item.resolution_summary = summary
        item.resolved_at = datetime.now().isoformat()
        if self.canon:
            self.canon.resolve_reader_question(suspense_id, chapter_id, summary)
            self._save_canon()
        return True

    def update_status(self, suspense_id: str, status: str) -> bool:
        self._refresh_from_canon()
        if suspense_id not in self._items:
            return False
        self._items[suspense_id].status = status
        if self.canon and suspense_id in self.canon.reader_questions:
            mapped = "answered" if status == "resolved" else status
            self.canon.reader_questions[suspense_id].status = mapped
            self.canon.reader_questions[suspense_id].updated_at = datetime.now().isoformat()
            self._save_canon()
        return True

    # ── Prompt building ──────────────────────────────────────────

    def build_suspense_reminder(self, current_chapter: int) -> str:
        self._refresh_from_canon()
        due = self.get_due_suspense(current_chapter)
        overdue = self.get_overdue_suspense(current_chapter)
        open_all = self.get_open_suspense()

        if not due and not overdue and not open_all:
            return ""

        lines = ["【悬念管理提醒】"]

        if overdue:
            lines.append(f"\n!! 以下 {len(overdue)} 个伏笔已过期未回收，请尽快处理:")
            for item in overdue:
                lines.append(f"  - [{item.suspense_id}] {item.question}")
                lines.append(f"    创建于第{item.created_chapter}章，最迟第{item.expected_resolution_end}章回收")
                lines.append(f"    紧迫度: {item.urgency}/10")

        if due:
            lines.append(f"\n>> 以下 {len(due)} 个伏笔应在当前章节开始回收:")
            for item in due:
                lines.append(f"  - [{item.suspense_id}] {item.question}")
                lines.append(f"    回收窗口: 第{item.expected_resolution_start}-{item.expected_resolution_end}章")
                if item.related_characters:
                    lines.append(f"    关联角色: {', '.join(item.related_characters)}")

        if open_all and not due:
            lines.append(f"\n当前开放悬念: {len(open_all)} 个")

        return "\n".join(lines)

    def build_all_suspense_summary(self) -> str:
        self._refresh_from_canon()
        if not self._items:
            return ""
        lines = ["【当前悬念总览】"]
        for item in self._items.values():
            icon = {"open": "?", "hinting": "~", "resolving": "→",
                    "resolved": "✓", "abandoned": "✗"}.get(item.status, "?")
            lines.append(
                f"  [{icon}] ch{item.created_chapter}-{item.expected_resolution_end} "
                f"(紧迫度{item.urgency}) {item.question}"
            )
        return "\n".join(lines)

    # ── Persistence ──────────────────────────────────────────────

    def save_to_db(self, work_id: str) -> int:
        self._refresh_from_canon()
        if not self._db:
            return 0
        count = 0
        for item in self._items.values():
            try:
                self._db.upsert_suspense_item(work_id, item.to_dict())
                count += 1
            except Exception:
                pass
        return count

    def load_from_db(self, work_id: str) -> int:
        if not self._db:
            return 0
        count = 0
        try:
            for d in self._db.get_suspense_items(work_id):
                self._items[d["suspense_id"]] = SuspenseItem.from_dict(d)
                count += 1
        except Exception:
            pass
        return count

    # V3.2: enhanced methods
    def add_clue(self, sid: str, clue: Dict[str, Any]) -> bool:
        self._refresh_from_canon()
        item = self._items.get(sid)
        if item:
            item.clues.append(clue)
            # Canon OS owns reveal progress; this legacy field is only a UI hint.
            item.reveal_progress = min(1.0, len(item.clues) / max(1, 5))
            return True
        return False

    def suggest_new_suspense(self, chapter_text: str, chapter_id: int,
                             characters: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        suggestions = []
        for kw, stype in [("?","mystery"),("难道","mystery"),("秘密","dramatic_irony"),
                          ("糟糕","cliffhanger"),("不对劲","slow_burn"),("失踪","mystery")]:
            if kw in chapter_text:
                suggestions.append({"type":stype,"keyword":kw,"chapter":chapter_id,
                                    "characters":characters or []})
        return suggestions[:3]

    def build_lifecycle_context(self, chapter: int) -> str:
        self._refresh_from_canon()
        open_items = [s for s in self._items.values() if s.status == "open"]
        if not open_items: return ""
        lines = ["【悬念进度】"]
        for s in open_items[:5]:
            bar = "█" * int(s.reveal_progress * 10) + "░" * (10 - int(s.reveal_progress * 10))
            lines.append(f"  {s.question} [{bar}] {s.reveal_progress:.0%}")
            if s.clues:
                lines.append(f"    线索({len(s.clues)}): {', '.join(c.get('content','')[:30] for c in s.clues[-3:])}")
        return "\n".join(lines)

    def get_item_count(self) -> int:
        self._refresh_from_canon()
        return len(self._items)
