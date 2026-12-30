"""
CharacterGraph — V2.4 character relationship network.
Maintains a graph of character relationships with:
  - Relationship edges (type, strength, interaction_count)
  - Relationship propagation (A→B, B→C ⇒ indirect A→C)
  - Intelligence chain tracking (how info flows between characters)
  - Alliance/opposition network analysis
"""

from typing import Dict, List, Optional, Set, Tuple, Any
from dataclasses import dataclass, field
from collections import defaultdict


@dataclass
class RelationEdge:
    """A directed relationship edge between two characters."""
    source: str
    target: str
    relation_type: str = "neutral"  # ally, enemy, mentor, lover, rival, family, neutral
    strength: float = 1.0           # 0.0-10.0
    interaction_count: int = 0
    first_interaction_chapter: int = 0
    last_interaction_chapter: int = 0
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "source": self.source, "target": self.target,
            "relation_type": self.relation_type, "strength": self.strength,
            "interaction_count": self.interaction_count,
            "first_interaction_chapter": self.first_interaction_chapter,
            "last_interaction_chapter": self.last_interaction_chapter,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "RelationEdge":
        return cls(
            source=d.get("source", ""), target=d.get("target", ""),
            relation_type=d.get("relation_type", "neutral"),
            strength=d.get("strength", 1.0),
            interaction_count=d.get("interaction_count", 0),
            first_interaction_chapter=d.get("first_interaction_chapter", 0),
            last_interaction_chapter=d.get("last_interaction_chapter", 0),
            notes=d.get("notes", ""),
        )


@dataclass
class IntelligenceChain:
    """Tracks how a piece of information flows between characters."""
    info_id: str
    info_description: str
    source_character: str
    chain: List[str] = field(default_factory=list)
    chapters: List[int] = field(default_factory=list)
    is_resolved: bool = False

    def add_hop(self, character: str, chapter: int):
        self.chain.append(character)
        self.chapters.append(chapter)

    def to_dict(self) -> dict:
        return {
            "info_id": self.info_id, "info_description": self.info_description,
            "source_character": self.source_character,
            "chain": self.chain, "chapters": self.chapters,
            "is_resolved": self.is_resolved,
        }


class CharacterGraph:
    """Character relationship graph with analysis capabilities."""

    def __init__(self):
        self._adj: Dict[str, Dict[str, RelationEdge]] = defaultdict(dict)
        self._intel_chains: Dict[str, IntelligenceChain] = {}

    def add_edge(self, source: str, target: str, relation_type: str = "neutral",
                 strength: float = 1.0, chapter: int = 0, notes: str = ""):
        """Add or update a relationship edge."""
        edge = self._adj[source].get(target)
        if edge:
            edge.interaction_count += 1
            edge.strength = max(edge.strength, strength)
            if chapter > edge.last_interaction_chapter:
                edge.last_interaction_chapter = chapter
            if notes:
                edge.notes = notes
        else:
            self._adj[source][target] = RelationEdge(
                source=source, target=target, relation_type=relation_type,
                strength=strength, interaction_count=1,
                first_interaction_chapter=chapter,
                last_interaction_chapter=chapter, notes=notes,
            )
        if target not in self._adj:
            self._adj[target] = {}

    def remove_edge(self, source: str, target: str):
        if source in self._adj and target in self._adj[source]:
            del self._adj[source][target]

    def get_edge(self, source: str, target: str) -> Optional[RelationEdge]:
        return self._adj.get(source, {}).get(target)

    def get_all_relationships(self, character: str) -> List[RelationEdge]:
        """All relationships involving a character (both directions)."""
        result = list(self._adj.get(character, {}).values())
        for src, targets in self._adj.items():
            if src != character and character in targets:
                result.append(targets[character])
        return result

    def find_path(self, source: str, target: str, max_depth: int = 4) -> Optional[List[str]]:
        """Shortest relationship path between two characters. BFS."""
        if source == target:
            return [source]
        visited = {source}
        queue = [(source, [source])]
        while queue:
            current, path = queue.pop(0)
            if len(path) > max_depth:
                continue
            for neighbor in self._adj.get(current, {}):
                if neighbor == target:
                    return path + [neighbor]
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append((neighbor, path + [neighbor]))
        return None

    # ================================================================
    # Intelligence tracking
    # ================================================================

    def add_intelligence(self, info_id: str, description: str,
                         source_character: str, chapter: int = 0):
        chain = IntelligenceChain(
            info_id=info_id, info_description=description,
            source_character=source_character,
        )
        chain.add_hop(source_character, chapter)
        self._intel_chains[info_id] = chain

    def spread_intelligence(self, info_id: str, to_character: str, chapter: int):
        if info_id in self._intel_chains:
            self._intel_chains[info_id].add_hop(to_character, chapter)

    def who_knows(self, info_id: str) -> List[str]:
        chain = self._intel_chains.get(info_id)
        return list(chain.chain) if chain else []

    # ================================================================
    # Alliance / opposition analysis
    # ================================================================

    def get_allies(self, character: str, min_strength: float = 3.0) -> List[str]:
        allies = []
        for target, edge in self._adj.get(character, {}).items():
            if edge.relation_type in ("ally", "mentor", "lover", "family") and edge.strength >= min_strength:
                allies.append(target)
        return allies

    def get_enemies(self, character: str, min_strength: float = 3.0) -> List[str]:
        enemies = []
        for target, edge in self._adj.get(character, {}).items():
            if edge.relation_type in ("enemy", "rival") and edge.strength >= min_strength:
                enemies.append(target)
        return enemies

    def find_alliance_clusters(self) -> List[Set[str]]:
        """Find allied character clusters using union-find."""
        parent: Dict[str, str] = {}

        def find(x):
            if x not in parent:
                parent[x] = x
            if parent[x] != x:
                parent[x] = find(parent[x])
            return parent[x]

        def union(x, y):
            px, py = find(x), find(y)
            if px != py:
                parent[px] = py

        for src in self._adj:
            find(src)
            for tgt in self._adj[src]:
                find(tgt)

        for src, targets in self._adj.items():
            for tgt, edge in targets.items():
                if edge.relation_type in ("ally", "mentor", "lover", "family") and edge.strength >= 3.0:
                    union(src, tgt)

        clusters: Dict[str, Set[str]] = defaultdict(set)
        for char in parent:
            clusters[find(char)].add(char)
        return list(clusters.values())

    def get_opposition_pairs(self, min_strength: float = 3.0) -> List[Tuple[str, str, str]]:
        pairs = []
        seen = set()
        for src, targets in self._adj.items():
            for tgt, edge in targets.items():
                if edge.relation_type in ("enemy", "rival") and edge.strength >= min_strength:
                    key = tuple(sorted([src, tgt]))
                    if key not in seen:
                        seen.add(key)
                        pairs.append((src, tgt, edge.relation_type))
        return pairs

    def get_most_connected(self, top_n: int = 5) -> List[Tuple[str, int]]:
        degrees: Dict[str, int] = defaultdict(int)
        for src, targets in self._adj.items():
            degrees[src] += len(targets)
            for tgt in targets:
                degrees[tgt] += 1
        return sorted(degrees.items(), key=lambda x: x[1], reverse=True)[:top_n]

    # ================================================================
    # Relationship propagation
    # ================================================================

    def propagate_relationships(self) -> int:
        """Propagate indirect relationships: friend-of-friend → weak ally."""
        new_edges = []
        for a in list(self._adj.keys()):
            for b, ab_edge in self._adj.get(a, {}).items():
                for c, bc_edge in self._adj.get(b, {}).items():
                    if c == a or c in self._adj.get(a, {}):
                        continue
                    if ab_edge.relation_type in ("ally", "mentor", "lover", "family") and \
                       bc_edge.relation_type in ("ally", "mentor", "lover", "family"):
                        new_edges.append(RelationEdge(
                            source=a, target=c, relation_type="ally",
                            strength=min(ab_edge.strength, bc_edge.strength) * 0.5,
                            notes=f"间接: {a}→{b}→{c}",
                        ))
        for edge in new_edges:
            self._adj[edge.source][edge.target] = edge
        return len(new_edges)

    # ================================================================
    # Serialization
    # ================================================================

    def to_dict(self) -> dict:
        adj_dict = {}
        for src, targets in self._adj.items():
            adj_dict[src] = {tgt: edge.to_dict() for tgt, edge in targets.items()}
        return {
            "edges": adj_dict,
            "intelligence_chains": {k: v.to_dict() for k, v in self._intel_chains.items()},
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterGraph":
        graph = cls()
        for src, targets in d.get("edges", {}).items():
            for tgt, edge_data in targets.items():
                graph._adj[src][tgt] = RelationEdge.from_dict(edge_data)
        for info_id, chain_data in d.get("intelligence_chains", {}).items():
            graph._intel_chains[info_id] = IntelligenceChain(
                info_id=chain_data.get("info_id", info_id),
                info_description=chain_data.get("info_description", ""),
                source_character=chain_data.get("source_character", ""),
                chain=chain_data.get("chain", []),
                chapters=chain_data.get("chapters", []),
                is_resolved=chain_data.get("is_resolved", False),
            )
        return graph

    # ================================================================
    # Prompt injection
    # ================================================================

    RELATION_LABELS = {
        "ally": "盟友", "enemy": "敌人", "mentor": "师徒",
        "lover": "恋人", "rival": "对手", "family": "亲属",
        "neutral": "中立", "neutral_tension": "间接对立",
    }

    def to_prompt(self, focus_characters: Optional[List[str]] = None,
                  max_edges: int = 15) -> str:
        """Compact text summary for writing prompt injection."""
        lines = ["【角色关系网络】"]
        chars = focus_characters if focus_characters else list(self._adj.keys())[:10]
        edge_count = 0
        for char in chars:
            edges = self.get_all_relationships(char)
            if not edges:
                continue
            related = []
            for e in edges[:3]:
                other = e.target if e.source == char else e.source
                label = self.RELATION_LABELS.get(e.relation_type, e.relation_type)
                related.append(f"{other}({label})")
            if related:
                lines.append(f"  {char} → {', '.join(related)}")
                edge_count += len(related)
                if edge_count >= max_edges:
                    break

        clusters = self.find_alliance_clusters()
        if clusters:
            cluster_strs = ["  " + " ↔ ".join(sorted(c)) for c in clusters if len(c) >= 2]
            if cluster_strs:
                lines.append("【联盟聚类】")
                lines.extend(cluster_strs)

        pairs = self.get_opposition_pairs()
        if pairs:
            lines.append("【对立关系】")
            for a, b, rel in pairs[:5]:
                lines.append(f"  {a} ⚔ {b} ({rel})")

        return "\n".join(lines)

    def summary(self) -> Dict[str, Any]:
        all_chars = set(self._adj.keys())
        for targets in self._adj.values():
            all_chars.update(targets.keys())
        edge_count = sum(len(targets) for targets in self._adj.values())
        return {
            "total_characters": len(all_chars),
            "total_edges": edge_count,
            "alliance_clusters": len(self.find_alliance_clusters()),
            "opposition_pairs": len(self.get_opposition_pairs()),
            "intelligence_chains": len(self._intel_chains),
            "most_connected": self.get_most_connected(5),
        }
