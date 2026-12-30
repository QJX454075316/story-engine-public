"""
Relationship Matrix — multi-dimensional character relationships.

Replaces the flat Relationship(type, intensity) with a 6-dimension matrix
that tracks public vs private face, and accumulates change history.
"""

from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from datetime import datetime


DIMENSIONS = ["trust", "respect", "fear", "affection", "dependency", "hostility"]

RELATIONSHIP_STAGES = ["陌生", "接触", "合作", "信任", "依赖", "羁绊", "生死与共", "裂痕", "背叛", "敌对"]
STAGE_THRESHOLDS = [
    ("生死与共", lambda d: d.get("affection", 0) >= 8.5 and d.get("trust", 0) >= 8.5 and d.get("hostility", 0) <= 1.0),
    ("羁绊", lambda d: d.get("affection", 0) >= 7.0 and d.get("trust", 0) >= 7.0 and d.get("hostility", 0) <= 2.0),
    ("依赖", lambda d: d.get("dependency", 0) >= 7.0 or (d.get("affection", 0) >= 6.0 and d.get("trust", 0) >= 7.0)),
    ("信任", lambda d: d.get("trust", 0) >= 7.0 and d.get("hostility", 0) <= 3.0),
    ("合作", lambda d: d.get("trust", 0) >= 5.0 and d.get("hostility", 0) <= 5.0),
    ("接触", lambda d: max(d.get("trust", 0), d.get("affection", 0), d.get("hostility", 0)) >= 3.0),
    # V3.0 negative path
    ("敌对", lambda d: d.get("hostility", 0) >= 7.0 and d.get("trust", 0) <= 2.0),
    ("背叛", lambda d: d.get("hostility", 0) >= 5.0 and d.get("trust", 0) <= 4.0),
    ("裂痕", lambda d: d.get("trust", 0) <= 5.0 and d.get("hostility", 0) >= 2.0),
    ("陌生", lambda d: True),
]


@dataclass
class RelationEvent:
    """A key turning point in a relationship."""
    chapter_id: int = 0
    event_summary: str = ""
    dimension_deltas: Dict[str, float] = field(default_factory=dict)
    timestamp: str = ""

    def to_dict(self) -> dict:
        return {"chapter_id": self.chapter_id, "event_summary": self.event_summary, "dimension_deltas": self.dimension_deltas, "timestamp": self.timestamp or datetime.now().isoformat()}

    @classmethod
    def from_dict(cls, d: dict) -> "RelationEvent":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class RelationshipMatrix:
    """Multi-dimensional relationship between two characters."""
    source_id: str
    target_id: str
    dimensions: Dict[str, float] = field(default_factory=lambda: {"trust": 5.0, "respect": 5.0, "fear": 1.0, "affection": 3.0, "dependency": 2.0, "hostility": 2.0})
    history: List[RelationEvent] = field(default_factory=list)
    public_facing: str = ""
    private_facing: str = ""
    relationship_stage: str = "陌生"
    last_interaction_chapter: int = 0

    def __post_init__(self):
        if self.relationship_stage == "陌生" and any(v > 3.0 for v in self.dimensions.values()):
            self._recompute_stage()

    def to_dict(self) -> dict:
        return {"source_id": self.source_id, "target_id": self.target_id, "dimensions": self.dimensions, "history": [h.to_dict() for h in self.history], "public_facing": self.public_facing, "private_facing": self.private_facing, "relationship_stage": self.relationship_stage, "last_interaction_chapter": self.last_interaction_chapter}

    @classmethod
    def from_dict(cls, d: dict) -> "RelationshipMatrix":
        return cls(source_id=d.get("source_id", ""), target_id=d.get("target_id", ""), dimensions=d.get("dimensions", {}), history=[RelationEvent.from_dict(h) for h in d.get("history", [])], public_facing=d.get("public_facing", ""), private_facing=d.get("private_facing", ""), relationship_stage=d.get("relationship_stage", "陌生"), last_interaction_chapter=d.get("last_interaction_chapter", 0))

    @classmethod
    def from_legacy(cls, relation) -> "RelationshipMatrix":
        """Create from legacy character.Relationship."""
        dims = {d: 5.0 for d in DIMENSIONS}
        rtype = getattr(relation, 'relation_type', '')
        intensity = float(getattr(relation, 'intensity', 5) or 5)
        if "敌" in rtype or "仇" in rtype:
            dims["hostility"] = min(10.0, intensity)
            dims["trust"] = max(0.0, 10.0 - intensity)
            dims["affection"] = max(0.0, 5.0 - intensity * 0.5)
        elif "友" in rtype or "盟" in rtype:
            dims["trust"] = min(10.0, intensity)
            dims["affection"] = min(10.0, intensity * 0.8)
            dims["hostility"] = max(0.0, 5.0 - intensity * 0.5)
        elif any(k in rtype for k in ["家", "亲", "母", "父", "兄", "弟", "姐", "妹"]):
            dims["affection"] = min(10.0, intensity)
            dims["dependency"] = min(10.0, intensity * 0.7)
            dims["trust"] = min(10.0, intensity)
        elif "师" in rtype or "徒" in rtype:
            dims["respect"] = min(10.0, intensity)
            dims["trust"] = min(10.0, intensity * 0.8)
        mat = cls(source_id="", target_id=getattr(relation, 'target_name', ''), dimensions=dims, public_facing=getattr(relation, 'current_attitude', '') or rtype, private_facing=getattr(relation, 'description', ''))
        mat._recompute_stage()
        return mat

    def update_dimension(self, dim: str, delta: float, reason: str = "", chapter_id: int = 0) -> None:
        if dim in self.dimensions:
            self.dimensions[dim] = max(0.0, min(10.0, self.dimensions[dim] + delta))
            self._recompute_stage()
            if reason:
                self.history.append(RelationEvent(chapter_id=chapter_id, event_summary=reason, dimension_deltas={dim: delta}, timestamp=datetime.now().isoformat()))

    def get_dimension(self, dim: str) -> float:
        return self.dimensions.get(dim, 5.0)

    def describe(self) -> str:
        dominant = sorted(self.dimensions.items(), key=lambda x: -x[1])
        top = dominant[0]
        if top[1] > 7.0:
            labels = {"hostility": "敌对关系", "affection": "亲密关系", "trust": "高度信任", "respect": "高度尊重", "fear": "恐惧支配", "dependency": "深度依赖"}
            return labels.get(top[0], f"{top[0]}关系")
        return self.private_facing or self.public_facing or f"{top[0]}({top[1]:.0f})"

    def _recompute_stage(self) -> None:
        """Derive relationship_stage from current dimension values."""
        for stage, check in STAGE_THRESHOLDS:
            if check(self.dimensions):
                self.relationship_stage = stage
                return

    def to_prompt_compact(self) -> str:
        dominant = sorted(self.dimensions.items(), key=lambda x: -x[1])
        dims_str = ", ".join(f"{d}({v:.0f})" for d, v in dominant[:2])
        stage_str = f"[{self.relationship_stage}]"
        face = ""
        if self.private_facing and self.private_facing != self.public_facing:
            face = f" 表面:{self.public_facing}" if self.public_facing else ""
        return f"关系[{self.target_id}] {stage_str}: {dims_str}. {self.describe()}{face}"

    def is_enemy(self) -> bool:
        return self.dimensions.get("hostility", 0) > 7.0

    def is_ally(self) -> bool:
        return self.dimensions.get("trust", 0) > 7.0

    def is_close(self) -> bool:
        return self.dimensions.get("affection", 0) > 7.0

    def passive_decay(self, decay_rate: float = 0.1) -> None:
        """Drift all dimensions toward neutral (5.0) when no interaction occurs."""
        for dim in DIMENSIONS:
            current = self.dimensions.get(dim, 5.0)
            drift = (5.0 - current) * decay_rate
            self.dimensions[dim] = max(0.0, min(10.0, current + drift))
        self._recompute_stage()

    def record_interaction(self, chapter_id: int) -> None:
        """Mark that characters interacted in this chapter."""
        self.last_interaction_chapter = max(self.last_interaction_chapter, chapter_id)


class RelationshipManager:
    """Manages RelationshipMatrix instances across character pairs."""

    def __init__(self, db=None):
        self._db = db
        self._cache: Dict[Tuple[str, str], RelationshipMatrix] = {}

    def _key(self, a: str, b: str) -> Tuple[str, str]:
        return tuple(sorted([a, b]))

    def get(self, source_id: str, target_id: str) -> Optional[RelationshipMatrix]:
        k = self._key(source_id, target_id)
        if k in self._cache:
            return self._cache[k]
        if self._db:
            row = self._db.get_relationship_matrix(source_id, target_id)
            if row:
                matrix = RelationshipMatrix.from_dict(row)
                self._cache[k] = matrix
                return matrix
        return None

    def get_or_create(self, source_id: str, target_id: str) -> RelationshipMatrix:
        existing = self.get(source_id, target_id)
        if existing:
            return existing
        matrix = RelationshipMatrix(source_id=source_id, target_id=target_id)
        self._cache[self._key(source_id, target_id)] = matrix
        return matrix

    def get_or_create_all(self, character_ids: List[str]) -> Dict[Tuple[str, str], RelationshipMatrix]:
        result = {}
        for i, a in enumerate(character_ids):
            for b in character_ids[i + 1:]:
                result[self._key(a, b)] = self.get_or_create(a, b)
        return result

    def save(self, matrix: RelationshipMatrix) -> None:
        self._cache[self._key(matrix.source_id, matrix.target_id)] = matrix
        if self._db:
            self._db.upsert_relationship_matrix(matrix.to_dict())

    def evolve_passively(self, character_ids: List[str],
                         active_pairs: set = None,
                         current_chapter: int = 0,
                         decay_rate: float = 0.1) -> None:
        """Apply passive decay to all character pairs that did NOT interact this chapter.

        Args:
            character_ids: All character IDs to consider
            active_pairs: Set of (a, b) tuples that had interactions this chapter
            current_chapter: Current chapter number
            decay_rate: How fast dimensions drift toward 5.0 (0=none, 1=instant)
        """
        active_pairs = active_pairs or set()
        for i, a in enumerate(character_ids):
            for b in character_ids[i + 1:]:
                matrix = self.get_or_create(a, b)
                pair = self._key(a, b)
                if pair not in active_pairs:
                    matrix.passive_decay(decay_rate)
                else:
                    matrix.record_interaction(current_chapter)
