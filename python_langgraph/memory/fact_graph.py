"""
Story Fact Graph (P11) — builds a relationship network between characters, locations,
events, objects, and secrets. Supports foreshadowing recovery and clue tracking.

Lightweight in-memory graph — no external library dependencies.
"""

import uuid
from typing import Dict, List, Optional, Any, Set
from dataclasses import dataclass, field
from datetime import datetime
from collections import deque


@dataclass
class GraphNode:
    node_id: str
    node_type: str      # character | location | event | object | secret | mystery
    label: str
    properties: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "node_id": self.node_id, "node_type": self.node_type,
            "label": self.label, "properties": self.properties,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "GraphNode":
        return cls(
            node_id=d.get("node_id", ""), node_type=d.get("node_type", ""),
            label=d.get("label", ""), properties=d.get("properties", {}),
        )


@dataclass
class GraphEdge:
    edge_id: str
    source_id: str
    target_id: str
    relation_type: str  # investigates | owns | located_in | hides | connects_to | knows | suspects | witnessed | caused
    properties: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "edge_id": self.edge_id, "source_id": self.source_id,
            "target_id": self.target_id, "relation_type": self.relation_type,
            "properties": self.properties,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "GraphEdge":
        return cls(
            edge_id=d.get("edge_id", ""), source_id=d.get("source_id", ""),
            target_id=d.get("target_id", ""), relation_type=d.get("relation_type", ""),
            properties=d.get("properties", {}),
        )


FACT_TO_NODE_TYPE = {
    "CHARACTER_FACT": "character",
    "LOCATION_FACT": "location",
    "OBJECT_FACT": "object",
    "EVENT_FACT": "event",
    "MYSTERY_FACT": "mystery",
    "SECRET_FACT": "secret",
}

RELATION_KEYWORDS = {
    "investigates": ["调查", "追查", "侦查", "搜索"],
    "owns": ["拥有", "持有", "携带", "佩戴"],
    "located_in": ["位于", "在", "出现于", "发现于"],
    "hides": ["隐藏", "掩盖", "隐瞒", "伪装"],
    "connects_to": ["关联", "联系", "连接", "相关"],
    "knows": ["知道", "了解", "认识", "清楚"],
    "suspects": ["怀疑", "推测", "猜疑"],
    "witnessed": ["目击", "目睹", "看到", "见证"],
    "caused": ["导致", "造成", "引起", "引发"],
}


class FactGraph:
    """Lightweight in-memory knowledge graph for story facts."""

    def __init__(self, db=None):
        self._db = db
        self._nodes: Dict[str, GraphNode] = {}
        self._edges: Dict[str, GraphEdge] = {}
        self._adj_out: Dict[str, List[str]] = {}
        self._adj_in: Dict[str, List[str]] = {}

    # ── Node operations ──────────────────────────────────────────

    def add_node(self, node: GraphNode) -> str:
        if node.node_id in self._nodes:
            self._nodes[node.node_id].properties.update(node.properties)
        else:
            self._nodes[node.node_id] = node
            self._adj_out.setdefault(node.node_id, [])
            self._adj_in.setdefault(node.node_id, [])
        return node.node_id

    def get_node(self, node_id: str) -> Optional[GraphNode]:
        return self._nodes.get(node_id)

    def find_nodes_by_type(self, node_type: str) -> List[GraphNode]:
        return [n for n in self._nodes.values() if n.node_type == node_type]

    def find_nodes_by_label(self, label: str, exact: bool = False) -> List[GraphNode]:
        if exact:
            return [n for n in self._nodes.values() if n.label == label]
        return [n for n in self._nodes.values() if label in n.label]

    # ── Edge operations ──────────────────────────────────────────

    def add_edge(self, edge: GraphEdge) -> str:
        if edge.edge_id in self._edges:
            self._edges[edge.edge_id].properties.update(edge.properties)
        else:
            self._edges[edge.edge_id] = edge
            self._adj_out.setdefault(edge.source_id, []).append(edge.edge_id)
            self._adj_in.setdefault(edge.target_id, []).append(edge.edge_id)
        return edge.edge_id

    def get_edge(self, edge_id: str) -> Optional[GraphEdge]:
        return self._edges.get(edge_id)

    # ── Graph traversal ──────────────────────────────────────────

    def get_neighbors(self, node_id: str, depth: int = 1) -> List[GraphNode]:
        if node_id not in self._nodes:
            return []
        visited: Set[str] = {node_id}
        frontier = deque([(node_id, 0)])
        result = []
        while frontier:
            current, d = frontier.popleft()
            if d >= depth:
                continue
            for edge_id in self._adj_out.get(current, []):
                edge = self._edges.get(edge_id)
                if edge and edge.target_id not in visited:
                    visited.add(edge.target_id)
                    node = self._nodes.get(edge.target_id)
                    if node:
                        result.append(node)
                    frontier.append((edge.target_id, d + 1))
            for edge_id in self._adj_in.get(current, []):
                edge = self._edges.get(edge_id)
                if edge and edge.source_id not in visited:
                    visited.add(edge.source_id)
                    node = self._nodes.get(edge.source_id)
                    if node:
                        result.append(node)
                    frontier.append((edge.source_id, d + 1))
        return result

    def get_outgoing_edges(self, node_id: str) -> List[GraphEdge]:
        return [self._edges[eid] for eid in self._adj_out.get(node_id, [])
                if eid in self._edges]

    def get_incoming_edges(self, node_id: str) -> List[GraphEdge]:
        return [self._edges[eid] for eid in self._adj_in.get(node_id, [])
                if eid in self._edges]

    def find_path(self, source_id: str, target_id: str) -> List[GraphEdge]:
        if source_id == target_id:
            return []
        if source_id not in self._nodes or target_id not in self._nodes:
            return []
        visited = {source_id}
        parent: Dict[str, Optional[str]] = {source_id: None}
        edge_to: Dict[str, Optional[str]] = {source_id: None}
        queue = deque([source_id])
        while queue:
            current = queue.popleft()
            if current == target_id:
                path = []
                node = target_id
                while node != source_id:
                    eid = edge_to[node]
                    if eid and eid in self._edges:
                        path.append(self._edges[eid])
                    node = parent[node]
                path.reverse()
                return path
            for edge_id in self._adj_out.get(current, []):
                edge = self._edges.get(edge_id)
                if edge and edge.target_id not in visited:
                    visited.add(edge.target_id)
                    parent[edge.target_id] = current
                    edge_to[edge.target_id] = edge_id
                    queue.append(edge.target_id)
            for edge_id in self._adj_in.get(current, []):
                edge = self._edges.get(edge_id)
                if edge and edge.source_id not in visited:
                    visited.add(edge.source_id)
                    parent[edge.source_id] = current
                    edge_to[edge.source_id] = edge_id
                    queue.append(edge.source_id)
        return []

    def trace_clues(self, origin_id: str, max_depth: int = 3) -> List[GraphEdge]:
        if origin_id not in self._nodes:
            return []
        visited_edges: Set[str] = set()
        visited_nodes: Set[str] = {origin_id}
        frontier = deque([(origin_id, 0)])
        while frontier:
            current, d = frontier.popleft()
            if d >= max_depth:
                continue
            for edge_id in self._adj_out.get(current, []):
                if edge_id in visited_edges:
                    continue
                visited_edges.add(edge_id)
                edge = self._edges.get(edge_id)
                if edge and edge.target_id not in visited_nodes:
                    visited_nodes.add(edge.target_id)
                    frontier.append((edge.target_id, d + 1))
            for edge_id in self._adj_in.get(current, []):
                if edge_id in visited_edges:
                    continue
                visited_edges.add(edge_id)
                edge = self._edges.get(edge_id)
                if edge and edge.source_id not in visited_nodes:
                    visited_nodes.add(edge.source_id)
                    frontier.append((edge.source_id, d + 1))
        return [self._edges[eid] for eid in visited_edges]

    def get_unresolved_nodes(self) -> List[GraphNode]:
        return [
            n for n in self._nodes.values()
            if n.node_type in ("mystery", "secret")
            and not n.properties.get("resolved", False)
        ]

    # ── Building from facts ──────────────────────────────────────

    def load_from_facts(self, facts: List[Any]) -> None:
        for fact in facts:
            fact_dict = fact.to_dict() if hasattr(fact, "to_dict") else fact
            fact_type = fact_dict.get("fact_type", "")
            content = fact_dict.get("content", "")
            source_chapter = fact_dict.get("source_chapter", 0)
            importance = fact_dict.get("importance", 5)
            fact_id = fact_dict.get("fact_id", str(uuid.uuid4()))
            node_type = FACT_TO_NODE_TYPE.get(fact_type, "event")
            node = GraphNode(
                node_id=fact_id, node_type=node_type, label=content[:80],
                properties={
                    "fact_type": fact_type, "source_chapter": source_chapter,
                    "importance": importance, "full_content": content, "resolved": False,
                },
            )
            self.add_node(node)
            for char_name, relation_type in self._detect_relations(content):
                char_node_id = self._find_or_create_character_node(char_name)
                if char_node_id and char_node_id != fact_id:
                    edge = GraphEdge(
                        edge_id=f"edge_{fact_id}_{char_node_id}",
                        source_id=char_node_id, target_id=fact_id,
                        relation_type=relation_type,
                        properties={"source_chapter": source_chapter},
                    )
                    self.add_edge(edge)

    def _find_or_create_character_node(self, name: str) -> Optional[str]:
        for nid, node in self._nodes.items():
            if node.node_type == "character" and node.label == name:
                return nid
        cid = f"char_node_{name}"
        self.add_node(GraphNode(node_id=cid, node_type="character", label=name,
                                properties={"importance": 5, "resolved": False}))
        return cid

    def _detect_relations(self, content: str) -> List[tuple]:
        results = []
        for relation_type, keywords in RELATION_KEYWORDS.items():
            for kw in keywords:
                idx = content.find(kw)
                if idx >= 0:
                    before = content[max(0, idx - 20):idx]
                    after = content[idx + len(kw):idx + len(kw) + 20]
                    for fragment in [before, after]:
                        for char in self._extract_names(fragment):
                            results.append((char, relation_type))
        return results

    def _extract_names(self, text: str) -> List[str]:
        import re
        names = re.findall(r'[一-鿿]{2,3}', text)
        stop_words = {"这个", "那个", "什么", "怎么", "为什么", "可以", "已经",
                      "他们", "我们", "但是", "因为", "所以", "不过", "然后",
                      "就是", "还是", "只是", "不是", "没有", "知道", "发现",
                      "应该", "可能", "一定", "非常", "比较", "特别", "之后",
                      "现在", "突然", "似乎", "仿佛", "好像", "也许", "或许"}
        return [n for n in names if n not in stop_words]

    # ── Prompt generation ────────────────────────────────────────

    def to_prompt(self, character_name: str = "", max_nodes: int = 20) -> str:
        lines = ["【故事知识图谱】"]
        relevant_nodes: Set[str] = set()
        if character_name:
            char_nodes = self.find_nodes_by_label(character_name, exact=True)
            if char_nodes:
                cn = char_nodes[0]
                neighbors = self.get_neighbors(cn.node_id, depth=2)
                relevant_nodes.add(cn.node_id)
                for n in neighbors[:max_nodes]:
                    relevant_nodes.add(n.node_id)
        if not relevant_nodes:
            for node in list(self._nodes.values())[:max_nodes]:
                relevant_nodes.add(node.node_id)
        for nid in relevant_nodes:
            node = self._nodes.get(nid)
            if not node:
                continue
            resolved = "✓" if node.properties.get("resolved") else "?"
            lines.append(f"  [{node.node_type}] {node.label} [{resolved}]")
            for edge in self.get_outgoing_edges(nid):
                target = self._nodes.get(edge.target_id)
                if target and target.node_id in relevant_nodes:
                    lines.append(f"    --[{edge.relation_type}]--> {target.label}")
        return "\n".join(lines)

    # ── Persistence ──────────────────────────────────────────────

    def save_to_db(self, work_id: str) -> int:
        if not self._db:
            return 0
        count = 0
        for node in self._nodes.values():
            try:
                self._db.upsert_graph_node(work_id, node.to_dict())
                count += 1
            except Exception:
                pass
        for edge in self._edges.values():
            try:
                self._db.upsert_graph_edge(work_id, edge.to_dict())
                count += 1
            except Exception:
                pass
        return count

    def load_from_db(self, work_id: str) -> int:
        if not self._db:
            return 0
        count = 0
        try:
            for n in self._db.get_graph_nodes(work_id):
                self.add_node(GraphNode.from_dict(n))
                count += 1
        except Exception:
            pass
        try:
            for e in self._db.get_graph_edges(work_id):
                self.add_edge(GraphEdge.from_dict(e))
                count += 1
        except Exception:
            pass
        return count

    def get_node_count(self) -> int:
        return len(self._nodes)

    def get_edge_count(self) -> int:
        return len(self._edges)
