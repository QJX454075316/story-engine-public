"""
Relationship Arc Engine — tracks multi-dimensional relationship progression for romance novels.
Measures: affection, trust, dependency, possessiveness, misunderstanding across relationship stages.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class RelationshipMetrics:
    """Quantified relationship dimensions between two characters."""
    affection: float = 0.0       # 好感度 0-10
    trust: float = 0.0           # 信任度 0-10
    dependency: float = 0.0      # 依赖度 0-10
    possessiveness: float = 0.0  # 占有欲 0-10
    misunderstanding: float = 0.0  # 误会指数 0-10 (lower is better)
    tension: float = 0.0         # 张力 0-10

    def to_dict(self) -> dict:
        return {
            "affection": self.affection, "trust": self.trust,
            "dependency": self.dependency, "possessiveness": self.possessiveness,
            "misunderstanding": self.misunderstanding, "tension": self.tension,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "RelationshipMetrics":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def apply_event(self, event_type: str, intensity: float = 1.0) -> None:
        """Apply a relationship event and update metrics."""
        deltas = {
            "meet_cute": {"affection": 2, "tension": 1},
            "rescue": {"affection": 3, "trust": 2, "dependency": 1},
            "confession": {"affection": 2, "trust": 1, "tension": -1},
            "betrayal": {"trust": -4, "affection": -2, "misunderstanding": 5, "tension": 3},
            "reconciliation": {"trust": 3, "affection": 2, "misunderstanding": -3, "tension": -2},
            "misunderstanding": {"misunderstanding": 3, "tension": 2},
            "rival_appears": {"possessiveness": 2, "tension": 2, "misunderstanding": 1},
            "sacrifice": {"affection": 4, "trust": 3, "dependency": 2},
            "separation": {"dependency": -1, "affection": 1, "tension": 1},
            "first_date": {"affection": 2, "trust": 1, "tension": -1},
        }
        for dim, delta in deltas.get(event_type, {}).items():
            current = getattr(self, dim, 0)
            setattr(self, dim, max(0.0, min(10.0, current + delta * intensity)))


class RelationshipArcEngine:
    """Manages relationship progression between character pairs."""

    STAGES = ["attraction", "uncertainty", "confession", "trial", "deepening", "commitment"]
    STAGE_LABELS = {
        "attraction": "吸引期", "uncertainty": "不确定期", "confession": "告白期",
        "trial": "考验期", "deepening": "深化期", "commitment": "承诺期",
    }

    def __init__(self):
        self._pairs: Dict[str, RelationshipMetrics] = {}
        self._stages: Dict[str, str] = {}
        self._history: Dict[str, List[dict]] = {}

    def _key(self, a: str, b: str) -> str:
        return "||".join(sorted([a, b]))

    def get_or_create(self, char_a: str, char_b: str) -> RelationshipMetrics:
        k = self._key(char_a, char_b)
        if k not in self._pairs:
            self._pairs[k] = RelationshipMetrics()
            self._stages[k] = "attraction"
            self._history[k] = []
        return self._pairs[k]

    def record_event(self, char_a: str, char_b: str, event_type: str,
                     intensity: float = 1.0, description: str = "") -> RelationshipMetrics:
        metrics = self.get_or_create(char_a, char_b)
        metrics.apply_event(event_type, intensity)
        k = self._key(char_a, char_b)
        self._history[k].append({
            "event_type": event_type, "intensity": intensity,
            "description": description, "timestamp": datetime.now().isoformat(),
        })
        self._recompute_stage(k, metrics)
        return metrics

    def get_stage(self, char_a: str, char_b: str) -> str:
        k = self._key(char_a, char_b)
        return self._stages.get(k, "attraction")

    def get_stage_label(self, char_a: str, char_b: str) -> str:
        return self.STAGE_LABELS.get(self.get_stage(char_a, char_b), "吸引期")

    def _recompute_stage(self, key: str, metrics: RelationshipMetrics) -> None:
        a = metrics.affection
        t = metrics.trust
        m = metrics.misunderstanding
        if a >= 8 and t >= 8 and m <= 1:
            self._stages[key] = "commitment"
        elif a >= 7 and t >= 7:
            self._stages[key] = "deepening"
        elif a >= 6 and t >= 5 and m <= 3:
            self._stages[key] = "trial"
        elif a >= 5 and t >= 4:
            self._stages[key] = "confession"
        elif a >= 3 or m >= 3:
            self._stages[key] = "uncertainty"

    def to_prompt(self, char_a: str, char_b: str) -> str:
        k = self._key(char_a, char_b)
        metrics = self._pairs.get(k, RelationshipMetrics())
        stage = self._stages.get(k, "attraction")
        stage_label = self.STAGE_LABELS.get(stage, "吸引期")
        lines = [
            f"【{char_a}<->{char_b} 关系状态】",
            f"阶段: {stage_label}",
            f"好感: {metrics.affection:.0f}/10 | 信任: {metrics.trust:.0f}/10",
            f"依赖: {metrics.dependency:.0f}/10 | 占有欲: {metrics.possessiveness:.0f}/10",
            f"误会: {metrics.misunderstanding:.0f}/10 | 张力: {metrics.tension:.0f}/10",
        ]
        recent = self._history.get(k, [])[-3:]
        if recent:
            lines.append("最近事件: " + ", ".join(e["event_type"] for e in recent))
        return "\n".join(lines)
