"""
QuestManager — V6.5 任务管理器.
Tracks MAIN/VOLUME/SIDE/CHARACTER/WORLD quests for 500万+ word novels.
"""

from typing import Dict, List
from dataclasses import dataclass, field


@dataclass
class Quest:
    id: str; title: str; quest_type: str = "side"
    progress: float = 0.0; priority: int = 5; status: str = "active"
    related_characters: List[str] = field(default_factory=list)
    def to_dict(self) -> dict: return self.__dict__
    @classmethod
    def from_dict(cls, d: dict): return cls(**{k:v for k,v in d.items() if k in cls.__dataclass_fields__})


class QuestManager:
    def __init__(self): self._quests: Dict[str, Quest] = {}

    def create(self, qid: str, title: str, qtype: str = "side", priority: int = 5) -> Quest:
        q = Quest(id=qid, title=title, quest_type=qtype, priority=priority)
        self._quests[qid] = q; return q

    def get_active(self, qtype: str = None) -> List[Quest]:
        qs = [q for q in self._quests.values() if q.status == "active"]
        return sorted((q for q in qs if not qtype or q.quest_type == qtype), key=lambda x: -x.priority)

    def update_progress(self, qid: str, delta: float):
        q = self._quests.get(qid)
        if q: q.progress = min(1.0, q.progress + delta)
        if q and q.progress >= 1.0: q.status = "completed"

    def build_context(self) -> str:
        active = self.get_active()
        if not active: return ""
        lines = ["【活跃任务】"]
        lbs = {"main":"主线","volume":"卷","side":"支线","character":"角色","world":"世界"}
        for q in active[:6]:
            bar = "█" * int(q.progress * 10) + "░" * (10 - int(q.progress * 10))
            lines.append(f"  [{lbs.get(q.quest_type,q.quest_type)}] {q.title} [{bar}] {q.progress:.0%}")
        return "\n".join(lines)

    def to_dict(self) -> dict: return {k:v.to_dict() for k,v in self._quests.items()}
    @classmethod
    def from_dict(cls, d: dict) -> "QuestManager":
        qm = cls()
        for k,v in d.items(): qm._quests[k] = Quest.from_dict(v)
        return qm
