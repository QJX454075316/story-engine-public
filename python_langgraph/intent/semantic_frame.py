"""Single semantic product consumed by planning and execution."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class SemanticFrame:
    primary_intent: str = "chat"
    candidate_intents: List[str] = field(default_factory=list)
    target_assets: List[str] = field(default_factory=list)
    operations: List[str] = field(default_factory=list)
    constraints: List[str] = field(default_factory=list)
    forbidden_actions: List[str] = field(default_factory=list)
    risk_level: str = "low"
    confidence: float = 0.0
    raw_intent: str = ""
    requires_planning: bool = False
    references: List[Dict[str, Any]] = field(default_factory=list)
    source: str = "regex"
    conflicts: List[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "primary_intent": self.primary_intent,
            "candidate_intents": list(self.candidate_intents),
            "target_assets": list(self.target_assets),
            "operations": list(self.operations),
            "constraints": list(self.constraints),
            "forbidden_actions": list(self.forbidden_actions),
            "risk_level": self.risk_level,
            "confidence": self.confidence,
            "raw_intent": self.raw_intent,
            "requires_planning": self.requires_planning,
            "references": [dict(item) for item in self.references],
            "source": self.source,
            "conflicts": list(self.conflicts),
            "reason": self.reason,
        }

