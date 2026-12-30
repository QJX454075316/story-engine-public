"""
StoryGraph — V5.0 统一叙事图.
Unifies PlotArc+Conflict+Foreshadow+Suspense into single narrative graph.
"""

from typing import Dict, List
from dataclasses import dataclass, field


NODE_TYPES = ["plot","conflict","foreshadow","mystery","reveal","quest","theme","symbol"]


@dataclass
class StoryNode:
    id: str; node_type: str; title: str = ""
    status: str = "active"; progress: float = 0.0
    importance: int = 5; chapter: int = 0
    related: List[str] = field(default_factory=list)
    description: str = ""
    def to_dict(self) -> dict: return self.__dict__
    @classmethod
    def from_dict(cls, d: dict): return cls(**{k:v for k,v in d.items() if k in cls.__dataclass_fields__})


class StoryGraphEngine:
    """Unified narrative graph: single snapshot replaces 4 separate build_context() calls."""

    def __init__(self):
        self._nodes: Dict[str, StoryNode] = {}; self._edges: Dict[str, List[str]] = {}

    def add_node(self, ntype: str, title: str, importance: int = 5, **kw) -> StoryNode:
        nid = f"{ntype}_{len(self._nodes)}"; node = StoryNode(id=nid, node_type=ntype, title=title, importance=importance, **kw)
        self._nodes[nid] = node; self._edges[nid] = []; return node

    def link(self, a: str, b: str):
        if a in self._edges: self._edges[a].append(b)
        if b in self._edges: self._edges[b].append(a)

    def get_by_type(self, t: str) -> List[StoryNode]:
        return [n for n in self._nodes.values() if n.node_type == t]

    def get_active(self) -> List[StoryNode]:
        return [n for n in self._nodes.values() if n.status in ("active","open","escalating")]

    def build_context(self) -> str:
        """Single unified snapshot for WriterAgent."""
        lines = ["【叙事图 — 当前状态】"]
        labels = {"plot":"主线","conflict":"冲突","foreshadow":"伏笔","mystery":"悬念","reveal":"揭示"}
        for ntype, label in labels.items():
            nodes = [n for n in self._nodes.values() if n.node_type == ntype and n.status != "resolved"]
            if not nodes: continue
            lines.append(f"\n{label}:")
            for n in sorted(nodes, key=lambda x: -x.importance)[:4]:
                p = f" {n.progress:.0%}" if n.progress else ""
                lines.append(f"  [{n.status}] {n.title}{p}")
        return "\n".join(lines)

    def get_snapshot(self) -> dict:
        return {"total":len(self._nodes), "by_type":{t:len(self.get_by_type(t)) for t in NODE_TYPES},
                "active":len(self.get_active()), "edges":sum(len(v) for v in self._edges.values())//2}

    def to_dict(self) -> dict:
        return {"nodes":{k:v.to_dict() for k,v in self._nodes.items()}, "edges":self._edges}
    @classmethod
    def from_dict(cls, d: dict) -> "StoryGraphEngine":
        g = cls()
        for k,v in d.get("nodes",{}).items(): g._nodes[k] = StoryNode.from_dict(v)
        g._edges = d.get("edges",{}); return g


# V6.5: StoryEvent — auto-trigger notification
@dataclass
class StoryEvent:
    id: str; ev_type: str  # FORESHADOW_OVERDUE/QUEST_UNLOCKED/CONFLICT_ESCALATED/DEADLINE_MISSED
    source_node: str; target_node: str = ""
    trigger_condition: str = ""; effects: List[str] = field(default_factory=list)
    def to_dict(self) -> dict: return self.__dict__

# V6.0: StoryRuntime — state machine with auto-trigger
class StoryRuntime:
    """Per-chapter .tick() advances story state machine."""

    def __init__(self, graph: StoryGraphEngine):
        self.graph = graph

    def tick(self, chapter: int, events: List[dict]) -> List[StoryNode]:
        triggered = []
        for node in list(self.graph._nodes.values()):
            if node.status == "completed" and hasattr(node, 'on_complete'):
                for target_id in getattr(node, 'on_complete', []):
                    target = self.graph._nodes.get(target_id)
                    if target and target.status == "locked":
                        target.status = "available"
                        triggered.append(target)
        return triggered

    def check_deadlines(self, chapter: int) -> List[StoryNode]:
        overdue = []
        for node in self.graph._nodes.values():
            dl = getattr(node, 'deadline_chapter', 0)
            if dl and dl < chapter and node.status not in ("completed","resolved"):
                node.status = "overdue"; overdue.append(node)
        return overdue

    def auto_advance(self, chapter: int) -> List[dict]:
        results = []
        triggered = self.tick(chapter, [])
        for n in triggered:
            results.append({"node": n.id, "action": "unlocked", "title": n.title})
        for n in self.check_deadlines(chapter):
            results.append({"node": n.id, "action": "overdue", "title": n.title})
        return results
