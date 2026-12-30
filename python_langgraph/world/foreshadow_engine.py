"""
ForeshadowEngine compatibility adapter.

Canon OS is the source of truth for setup/payoff lifecycle. This module keeps
the old plant/reinforce/due/pay_off API for legacy callers while forwarding
persistent state to CanonOS whenever a work path or CanonOS instance is given.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime
import uuid


TYPE_LABELS = {"character_secret":"角色秘密","chekhovs_gun":"道具伏笔",
               "plot_setup":"情节伏笔","mystery_question":"悬疑问题"}


@dataclass
class Foreshadow:
    id: str; foreshadow_type: str = "plot_setup"
    content: str = ""; chapter_planted: int = 0
    importance: int = 5
    reveal_window_start: int = 0; reveal_window_end: int = 0
    status: str = "planted"
    related_characters: List[str] = field(default_factory=list)
    related_plot_arc_id: str = ""
    payoff_chapter: int = 0; payoff_content: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def is_due(self, ch: int) -> bool:
        return (self.status != "paid_off" and self.reveal_window_start and
                self.reveal_window_start <= ch <= (self.reveal_window_end or 9999))

    def is_overdue(self, ch: int) -> bool:
        return (self.status != "paid_off" and self.reveal_window_end and
                ch > self.reveal_window_end)

    def to_dict(self) -> dict:
        return {"id":self.id,"foreshadow_type":self.foreshadow_type,
                "content":self.content,"chapter_planted":self.chapter_planted,
                "importance":self.importance,"reveal_window_start":self.reveal_window_start,
                "reveal_window_end":self.reveal_window_end,"status":self.status,
                "related_characters":self.related_characters,
                "related_plot_arc_id":self.related_plot_arc_id,
                "payoff_chapter":self.payoff_chapter,"payoff_content":self.payoff_content,
                "created_at":self.created_at}
    @classmethod
    def from_dict(cls, d: dict) -> "Foreshadow":
        return cls(d.get("id",""), d.get("foreshadow_type","plot_setup"),
                   d.get("content",""), d.get("chapter_planted",0),
                   d.get("importance",5), d.get("reveal_window_start",0),
                   d.get("reveal_window_end",0), d.get("status","planted"),
                   d.get("related_characters",[]), d.get("related_plot_arc_id",""),
                   d.get("payoff_chapter",0), d.get("payoff_content",""),
                   d.get("created_at",""))


class ForeshadowEngine:
    """Compatibility adapter over CanonOS setup tasks."""

    def __init__(self, work_path: str = "", canon=None):
        self._items: Dict[str, Foreshadow] = {}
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
        refreshed: Dict[str, Foreshadow] = {}
        for tid, task in getattr(self.canon, "setup_tasks", {}).items():
            node = getattr(self.canon, "nodes", {}).get(task.canon_id)
            previous = self._items.get(tid)
            refreshed[tid] = Foreshadow(
                id=tid,
                foreshadow_type=previous.foreshadow_type if previous else task.setup_type,
                content=task.content,
                chapter_planted=task.plant_chapter,
                importance=getattr(node, "importance", 5) if node else 5,
                reveal_window_start=task.payoff_window_start,
                reveal_window_end=task.payoff_window_end,
                status=task.status,
                related_characters=previous.related_characters if previous else [],
                related_plot_arc_id=previous.related_plot_arc_id if previous else "",
                payoff_chapter=task.payoff_chapter,
                payoff_content=task.payoff_content,
                created_at=task.created_at,
            )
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

    def plant(self, ftype: str, content: str, chapter: int,
              importance: int = 5, rstart: int = 0, rend: int = 0,
              chars: Optional[List[str]] = None, arc_id: str = "") -> Foreshadow:
        if self.canon:
            node = self.canon.register_node(
                title=content[:40] or "伏笔",
                actual_canon=content,
                canon_type="mystery" if ftype == "mystery_question" else "plot_fact",
                public_surface=content,
                importance=importance,
                disclosure_window_start=rstart,
                disclosure_window_end=rend,
            )
            task = self.canon.create_setup_task(
                node.id,
                content=content,
                setup_type="clue" if ftype in ("mystery_question", "chekhovs_gun") else "setup",
                plant_chapter=chapter,
                payoff_window_start=rstart,
                payoff_window_end=rend,
            )
            task.status = "planted"
            fid = task.id
        else:
            fid = f"fs_{uuid.uuid4().hex[:8]}"
        item = Foreshadow(id=fid, foreshadow_type=ftype, content=content,
                          chapter_planted=chapter, importance=importance,
                          reveal_window_start=rstart, reveal_window_end=rend,
                          related_characters=chars or [], related_plot_arc_id=arc_id)
        self._items[fid] = item
        self._save_canon()
        return item

    def get(self, fid: str) -> Optional[Foreshadow]:
        self._refresh_from_canon()
        return self._items.get(fid)

    def reinforce(self, fid: str, chapter: int) -> bool:
        self._refresh_from_canon()
        item = self._items.get(fid)
        if item and item.status in ("planted","hinted","reinforced"):
            item.status = "reinforced"
            if self.canon and fid in self.canon.setup_tasks:
                self.canon.setup_tasks[fid].status = "reinforced"
                self.canon.setup_tasks[fid].updated_at = datetime.now().isoformat()
                self._save_canon()
            return True
        return False

    def get_due_items(self, ch: int) -> List[Foreshadow]:
        self._refresh_from_canon()
        return [f for f in self._items.values() if f.is_due(ch)]

    def get_overdue_items(self, ch: int) -> List[Foreshadow]:
        self._refresh_from_canon()
        return [f for f in self._items.values() if f.is_overdue(ch)]

    def pay_off(self, fid: str, ch: int, content: str = "") -> bool:
        self._refresh_from_canon()
        item = self._items.get(fid)
        if item and item.status != "paid_off":
            item.status = "paid_off"; item.payoff_chapter = ch
            item.payoff_content = content
            if self.canon and fid in self.canon.setup_tasks:
                task = self.canon.setup_tasks[fid]
                task.status = "paid_off"
                task.payoff_chapter = ch
                task.payoff_content = content
                task.updated_at = datetime.now().isoformat()
                self._save_canon()
            return True
        return False

    def abandon(self, fid: str) -> bool:
        self._refresh_from_canon()
        item = self._items.get(fid)
        if item and item.status != "paid_off":
            item.status = "abandoned"
            if self.canon and fid in self.canon.setup_tasks:
                self.canon.setup_tasks[fid].status = "abandoned"
                self.canon.setup_tasks[fid].updated_at = datetime.now().isoformat()
                self._save_canon()
            return True
        return False

    def auto_update_status(self, ch: int) -> Dict[str, int]:
        self._refresh_from_canon()
        changed = {"to_due":0,"to_overdue":0}
        for item in self._items.values():
            if item.status == "paid_off": continue
            if item.is_overdue(ch) and item.status != "abandoned":
                item.status = "abandoned"; changed["to_overdue"] += 1
                if self.canon and item.id in self.canon.setup_tasks:
                    task = self.canon.setup_tasks[item.id]
                    task.status = "abandoned"
                    task.updated_at = datetime.now().isoformat()
            elif item.is_due(ch) and item.status != "due":
                item.status = "due"; changed["to_due"] += 1
                if self.canon and item.id in self.canon.setup_tasks:
                    task = self.canon.setup_tasks[item.id]
                    task.status = "due"
                    task.updated_at = datetime.now().isoformat()
        if changed["to_due"] or changed["to_overdue"]:
            self._save_canon()
        return changed

    def build_context(self, chapter: int) -> str:
        self._refresh_from_canon()
        due = self.get_due_items(chapter)
        overdue = self.get_overdue_items(chapter)
        active = [f for f in self._items.values()
                  if f.status in ("planted","hinted","reinforced") and f.reveal_window_start
                  and f.reveal_window_start <= chapter + 5]
        if not (due or overdue or active): return ""

        lines = ["【伏笔管理 — 必须关注以下伏笔状态】"]
        if overdue:
            lines.append("\n🔴 超期未回收 (必须立即处理):")
            for f in sorted(overdue, key=lambda x: -x.importance):
                over = chapter - f.reveal_window_end
                label = TYPE_LABELS.get(f.foreshadow_type, f.foreshadow_type)
                lines.append(f"  [{label}] {f.content}")
                lines.append(f"    第{f.chapter_planted}章埋设 | 应第{f.reveal_window_end}章前回收 | 已超期{over}章")
        if due:
            lines.append("\n⚠ 待回收:")
            for f in sorted(due, key=lambda x: -x.importance):
                label = TYPE_LABELS.get(f.foreshadow_type, f.foreshadow_type)
                lines.append(f"  [{label}] {f.content}")
                lines.append(f"    第{f.chapter_planted}章埋设 | 窗口: 第{f.reveal_window_start}-{f.reveal_window_end}章")
        if active and not (due or overdue):
            lines.append("\n✅ 可强化 (接近回收窗口):")
            for f in sorted(active, key=lambda x: -x.importance)[:3]:
                label = TYPE_LABELS.get(f.foreshadow_type, f.foreshadow_type)
                lines.append(f"  [{label}] {f.content}")
        return "\n".join(lines)

    def summary(self) -> Dict[str, Any]:
        self._refresh_from_canon()
        statuses = {}; total = len(self._items)
        for f in self._items.values():
            statuses[f.status] = statuses.get(f.status, 0) + 1
        return {"total":total,"by_status":statuses}

    def to_dict(self) -> dict:
        self._refresh_from_canon()
        return {fid: f.to_dict() for fid, f in self._items.items()}

    @classmethod
    def from_dict(cls, d: dict) -> "ForeshadowEngine":
        eng = cls()
        for fid, fd in d.items():
            eng._items[fid] = Foreshadow.from_dict(fd)
        return eng


class ForeshadowDebt:
    """V4.0: Tracks foreshadowing debt — planted vs resolved vs overdue."""

    def __init__(self, engine: ForeshadowEngine):
        self.engine = engine

    def calculate(self) -> dict:
        if getattr(self.engine, "canon", None):
            self.engine._refresh_from_canon()
            d = self.engine.canon.disclosure_debt(999999)
            return {
                "total_planted": len(getattr(self.engine.canon, "setup_tasks", {}) or {}),
                "resolved": sum(
                    1 for t in self.engine.canon.setup_tasks.values()
                    if t.status == "paid_off"
                ),
                "overdue": d.get("overdue_setups", 0),
                "active": max(0, len(getattr(self.engine.canon, "setup_tasks", {}) or {}) - d.get("overdue_setups", 0)),
                "debt_score": d.get("debt_score", 0),
                "should_throttle": d.get("should_throttle_new_setups", False),
                "advice": d.get("advice", ""),
            }
        items = list(self.engine._items.values())
        total = len(items)
        resolved = sum(1 for f in items if f.status == "paid_off")
        overdue = sum(1 for f in items if f.status == "abandoned")
        active = total - resolved - overdue
        debt_score = active + overdue * 2
        return {
            "total_planted": total, "resolved": resolved,
            "overdue": overdue, "active": active,
            "debt_score": debt_score,
            "should_throttle": debt_score > 20,
            "advice": "优先回收超期伏笔" if overdue > 0 else (
                "禁止新增伏笔" if debt_score > 20 else "可正常埋设"),
        }

    def build_context(self) -> str:
        d = self.calculate()
        if d["total_planted"] == 0: return ""
        lines = [f"【伏笔债务】已埋:{d['total_planted']} 回收:{d['resolved']} 超期:{d['overdue']} 债务:{d['debt_score']}"]
        if d["should_throttle"]:
            lines.append(f"⚠ 债务>20，禁止新增伏笔，优先回收超期项")
        if d["overdue"] > 3:
            lines.append(f"🔴 超期{d['overdue']}个，必须立即安排回收")
        return "\n".join(lines)
