"""
Clue Manager — tracks clue lifecycle in mystery novels.
Manages discovery, visibility, connections, and fair play compliance.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum


class ClueType(Enum):
    PHYSICAL = "physical"       # 物证
    TESTIMONY = "testimony"     # 证词
    DOCUMENT = "document"       # 文书
    DIGITAL = "digital"         # 数字证据
    BEHAVIORAL = "behavioral"   # 行为线索
    CIRCUMSTANTIAL = "circumstantial"  # 环境线索


class ClueImportance(Enum):
    CRITICAL = "critical"    # 核心线索，直接指向真相
    MAJOR = "major"          # 重要线索
    MINOR = "minor"          # 次要线索
    RED_HERRING = "red_herring"  # 红鲱鱼 (误导)


class ClueStatus(Enum):
    PLANTED = "planted"        # 已埋下
    DISCOVERED = "discovered"  # 角色已发现
    ANALYZED = "analyzed"      # 角色已分析
    CONFIRMED = "confirmed"    # 已确认真实
    DEBUNKED = "debunked"      # 已证实为红鲱鱼
    RESOLVED = "resolved"      # 已用于推理


@dataclass
class Clue:
    clue_id: str
    clue_type: ClueType
    description: str
    importance: ClueImportance = ClueImportance.MINOR
    planted_chapter: int = 0
    discovered_chapter: Optional[int] = None
    discovered_by: List[str] = field(default_factory=list)
    status: ClueStatus = ClueStatus.PLANTED
    connects_to: List[str] = field(default_factory=list)
    revealed_truth: Optional[str] = None
    notes: str = ""


class ClueManager:
    """Manages the full lifecycle of clues in a mystery novel."""

    def __init__(self):
        self._clues: Dict[str, Clue] = {}

    def add_clue(self, clue: Clue):
        self._clues[clue.clue_id] = clue

    def plant_clue(self, clue_id: str, clue_type: ClueType, description: str,
                   importance: ClueImportance, chapter: int, **kwargs) -> Clue:
        clue = Clue(clue_id=clue_id, clue_type=clue_type, description=description,
                    importance=importance, planted_chapter=chapter, **kwargs)
        self._clues[clue_id] = clue
        return clue

    def discover(self, clue_id: str, character: str, chapter: int):
        if clue_id in self._clues:
            c = self._clues[clue_id]
            c.status = ClueStatus.DISCOVERED
            c.discovered_chapter = chapter
            if character not in c.discovered_by:
                c.discovered_by.append(character)

    def analyze(self, clue_id: str) -> Optional[Clue]:
        if clue_id in self._clues:
            self._clues[clue_id].status = ClueStatus.ANALYZED
        return self._clues.get(clue_id)

    def debunk(self, clue_id: str) -> Optional[Clue]:
        """Mark a clue as a red herring — must give a logical reason."""
        if clue_id in self._clues:
            self._clues[clue_id].status = ClueStatus.DEBUNKED
        return self._clues.get(clue_id)

    def resolve(self, clue_id: str, revealed_truth: str):
        if clue_id in self._clues:
            c = self._clues[clue_id]
            c.status = ClueStatus.RESOLVED
            c.revealed_truth = revealed_truth

    def connect(self, clue_id_a: str, clue_id_b: str):
        """Connect two clues that point to the same truth."""
        if clue_id_a in self._clues:
            if clue_id_b not in self._clues[clue_id_a].connects_to:
                self._clues[clue_id_a].connects_to.append(clue_id_b)
        if clue_id_b in self._clues:
            if clue_id_a not in self._clues[clue_id_b].connects_to:
                self._clues[clue_id_b].connects_to.append(clue_id_a)

    def get_undiscovered(self) -> List[Clue]:
        return [c for c in self._clues.values() if c.status == ClueStatus.PLANTED]

    def get_discovered(self) -> List[Clue]:
        return [c for c in self._clues.values() if c.status in (ClueStatus.DISCOVERED, ClueStatus.ANALYZED)]

    def get_critical(self) -> List[Clue]:
        return [c for c in self._clues.values() if c.importance == ClueImportance.CRITICAL]

    def get_red_herrings(self) -> List[Clue]:
        return [c for c in self._clues.values() if c.importance == ClueImportance.RED_HERRING]

    def get_resolved(self) -> List[Clue]:
        return [c for c in self._clues.values() if c.status == ClueStatus.RESOLVED]

    def get_all(self) -> List[Clue]:
        return list(self._clues.values())

    def get_clue_chain(self, start_id: str) -> List[Clue]:
        """BFS trace connected clues starting from one clue."""
        visited = set()
        result = []
        queue = [start_id]
        while queue:
            cid = queue.pop(0)
            if cid in visited or cid not in self._clues:
                continue
            visited.add(cid)
            result.append(self._clues[cid])
            for conn in self._clues[cid].connects_to:
                if conn not in visited:
                    queue.append(conn)
        return result

    def check_fair_play(self) -> List[str]:
        """Check if the clue setup satisfies fair play rules. Returns issues."""
        issues = []
        clues = list(self._clues.values())
        critical = [c for c in clues if c.importance == ClueImportance.CRITICAL]
        for c in critical:
            if c.status == ClueStatus.PLANTED and c.planted_chapter > 0:
                # Critical clues still undiscovered are fine early on
                pass
        undiscovered = len(self.get_undiscovered())
        total = len(clues)
        if total > 0 and total < 3:
            issues.append("线索总量不足，悬疑小说至少需要3条线索")
        planted_only = [c for c in clues if c.status == ClueStatus.PLANTED]
        if len(planted_only) == total and total > 5:
            issues.append("所有线索仍处于埋设状态，需要让角色发现部分线索")
        return issues

    def to_prompt(self) -> str:
        """Generate a clue status summary for WriterAgent."""
        lines = ["【线索管理状态】"]
        for c in self._clues.values():
            status_cn = {"planted": "已埋", "discovered": "已发现", "analyzed": "已分析",
                         "confirmed": "已确认", "debunked": "已排除(红鲱鱼)", "resolved": "已破解"}
            imp_cn = {"critical": "核心", "major": "重要", "minor": "次要", "red_herring": "红鲱鱼"}
            st = status_cn.get(c.status.value, c.status.value)
            imp = imp_cn.get(c.importance.value, c.importance.value)
            who = f" [{','.join(c.discovered_by)}]" if c.discovered_by else ""
            lines.append(f"  [{imp}] {c.description[:60]} ({st}){who}")
        return "\n".join(lines)
