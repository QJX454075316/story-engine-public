"""Shared Agent OS data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class GoalRequest:
    """Normalized user goal before it becomes executable Story OS steps."""

    raw_text: str = ""
    goal_type: str = "query"
    target_assets: List[str] = field(default_factory=list)
    operations: List[str] = field(default_factory=list)
    constraints: List[str] = field(default_factory=list)
    forbidden_actions: List[str] = field(default_factory=list)
    success_criteria: List[str] = field(default_factory=list)
    risk_level: str = "low"
    confidence: float = 0.0
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "raw_text": self.raw_text,
            "goal_type": self.goal_type,
            "target_assets": list(self.target_assets),
            "operations": list(self.operations),
            "constraints": list(self.constraints),
            "forbidden_actions": list(self.forbidden_actions),
            "success_criteria": list(self.success_criteria),
            "risk_level": self.risk_level,
            "confidence": self.confidence,
            "reason": self.reason,
        }


@dataclass
class GateDecision:
    """Risk/ambiguity decision before executing a goal."""

    action: str = "execute"  # execute | preview | confirm
    risk_level: str = "low"
    message: str = ""
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "risk_level": self.risk_level,
            "message": self.message,
            "reasons": list(self.reasons),
        }


@dataclass
class VerificationIssue:
    """A concrete semantic or asset-level verification issue."""

    code: str
    message: str
    severity: str = "error"
    asset: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "severity": self.severity,
            "asset": self.asset,
        }


@dataclass
class VerificationResult:
    """Result of checking whether a goal step respected the user's request."""

    status: str = "passed"
    issues: List[VerificationIssue] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == "passed" and not self.issues

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "issues": [issue.to_dict() for issue in self.issues],
        }
