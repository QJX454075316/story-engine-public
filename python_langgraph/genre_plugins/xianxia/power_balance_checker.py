"""
Power Balance Checker — validates cultivation power scaling consistency.
Prevents power scaling collapse and ensures realm gaps are respected.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field

from .cultivation_engine import CultivationEngine


@dataclass
class PowerBalanceReport:
    passed: bool = True
    score: int = 100
    issues: List[Dict[str, Any]] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)


class PowerBalanceChecker:
    """Validates that power scaling is consistent in xianxia writing."""

    MAX_ALLOWED_GAP = 3  # Max realm gap for a plausible upset (with special means)

    def __init__(self, engine: CultivationEngine):
        self.engine = engine

    def check_all(self, chapter_events: List[Dict[str, Any]],
                  current_chapter: int) -> PowerBalanceReport:
        """Run all power balance checks on chapter events."""
        report = PowerBalanceReport()

        for event in chapter_events:
            self._check_realm_skipping(event, report)
            self._check_cost_enforcement(event, report)
            self._check_power_escalation(event, current_chapter, report)

        report.passed = report.score >= 60
        return report

    def _check_realm_skipping(self, event: Dict, report: PowerBalanceReport):
        """Check 1: No character should skip realms without explanation."""
        event_type = event.get("type", "").lower()
        if "breakthrough" not in event_type and "突破" not in event_type:
            return

        from_realm = event.get("from_realm", 0)
        to_realm = event.get("to_realm", 0)
        if isinstance(from_realm, str):
            r = self.engine.get_realm_by_name(from_realm)
            from_realm = r.level if r else 0
        if isinstance(to_realm, str):
            r = self.engine.get_realm_by_name(to_realm)
            to_realm = r.level if r else 0

        gap = to_realm - from_realm
        if gap > 2:
            report.score -= 20
            char = event.get("character", "未知")
            report.issues.append({
                "check": "realm_skipping",
                "character": char,
                "description": f"{char} 从第{from_realm}境直接跳过{gap}个境界到第{to_realm}境，需要充分的原因"
            })
            report.recommendations.append(f"为 {char} 的跨境界突破添加特殊机缘/代价说明")

    def _check_cost_enforcement(self, event: Dict, report: PowerBalanceReport):
        """Check 2: Significant actions should have costs."""
        event_type = event.get("type", "").lower()
        cost_required_types = ["breakthrough", "突破", "battle_victory",
                               "越级挑战", "forbidden_technique", "秘术"]

        if not any(t in event_type for t in cost_required_types):
            return

        cost_mentioned = event.get("cost", "") or event.get("代价", "") or event.get("consequence", "")
        if not cost_mentioned:
            report.score -= 5
            report.issues.append({
                "check": "cost_enforcement",
                "description": f"事件 '{event.get('description', event_type)}' 未提及代价"
            })

    def _check_power_escalation(self, event: Dict, chapter: int, report: PowerBalanceReport):
        """Check 3: Power progression should not escalate too fast."""
        event_type = event.get("type", "").lower()
        if "breakthrough" not in event_type and "突破" not in event_type:
            return

        if event.get("chapter_breakthrough_count", 0) > 2:
            report.score -= 10
            report.issues.append({
                "check": "power_escalation",
                "description": f"第{chapter}章有{event['chapter_breakthrough_count']}次突破，节奏过快"
            })
            report.recommendations.append("减少单章突破次数，每次突破后至少间隔1章巩固期")

    def check_battle_balance(self, char_a_realm: int, char_a_techniques: List[str],
                              char_b_realm: int, char_b_techniques: List[str],
                              outcome: str, special_factors: List[str] = None) -> List[str]:
        """Check if a battle outcome is plausible given realm differences."""
        issues = []
        gap = char_a_realm - char_b_realm
        special_factors = special_factors or []

        if abs(gap) > self.MAX_ALLOWED_GAP:
            weaker = "A" if gap > 0 else "B"
            if outcome == f"char_{weaker.lower()}_wins":
                if not special_factors:
                    issues.append(f"境界差距{abs(gap)}境过大，弱者获胜需要特殊因素(秘法/法宝/阵法/克制)")
                elif len(special_factors) < max(2, abs(gap) - self.MAX_ALLOWED_GAP + 1):
                    issues.append(f"境界差距{abs(gap)}境，当前特殊因素({len(special_factors)}项)可能不足以支撑弱者获胜")

        return issues

    def to_prompt(self, report: PowerBalanceReport) -> str:
        lines = ["【力量平衡检查】"]
        if report.passed:
            lines.append("✓ 通过 — 力量体系保持平衡")
        else:
            lines.append(f"✗ 未通过 (得分: {report.score}/100)")
            for r in report.recommendations:
                lines.append(f"  → {r}")
        for issue in report.issues:
            lines.append(f"  - [{issue.get('check','?')}] {issue.get('description','')}")
        return "\n".join(lines)
