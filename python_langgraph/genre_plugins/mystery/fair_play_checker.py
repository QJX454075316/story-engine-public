"""
Fair Play Checker — validates that mystery novels follow fair play conventions.
Readers must have a fair chance to solve the mystery before the reveal.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field

from .clue_manager import ClueManager, Clue, ClueImportance, ClueStatus


@dataclass
class FairPlayReport:
    passed: bool = True
    score: int = 100
    checks: List[Dict[str, Any]] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)


class FairPlayChecker:
    """Fair play validator for mystery novels. Runs 5 standard checks."""

    def check_all(self, clue_manager: ClueManager,
                  current_chapter: int,
                  total_chapters: int = 0) -> FairPlayReport:
        """Run all 5 fair play checks and return a report."""
        report = FairPlayReport()
        all_clues = clue_manager.get_all()

        self._check_clue_sufficiency(all_clues, current_chapter, total_chapters, report)
        self._check_premature_reveal(all_clues, current_chapter, total_chapters, report)
        self._check_red_herring_balance(all_clues, report)
        self._check_hidden_information(all_clues, report)
        self._check_late_clues(all_clues, current_chapter, total_chapters, report)

        report.passed = report.score >= 60
        return report

    def _check_clue_sufficiency(self, clues: List[Clue], current: int,
                                 total: int, report: FairPlayReport):
        """Check 1: Are there enough clues for the reader to solve the mystery?"""
        critical = [c for c in clues if c.importance == ClueImportance.CRITICAL]
        major = [c for c in clues if c.importance == ClueImportance.MAJOR]
        discovered_critical = [c for c in critical if c.status != ClueStatus.PLANTED]

        issues = []
        if len(critical) == 0 and current > 3:
            issues.append("尚未设置核心线索")
            report.score -= 20
        if len(critical) < 2 and total > 0 and current > total * 0.5:
            issues.append("核心线索不足2条，读者可能无法推理")
            report.score -= 10
        if len(critical) + len(major) < 5 and current > 5:
            issues.append("总线索量偏低，建议增加次要线索")
            report.score -= 5
        if discovered_critical and len(discovered_critical) < len(critical):
            remain = len(critical) - len(discovered_critical)
            if total > 0 and current > total * 0.8:
                issues.append(f"还有{remain}条核心线索未揭晓，可能导致真相一次性倾倒")

        if issues:
            report.checks.append({"check": "clue_sufficiency", "passed": False, "issues": issues})
        else:
            report.checks.append({"check": "clue_sufficiency", "passed": True, "issues": []})

    def _check_premature_reveal(self, clues: List[Clue], current: int,
                                 total: int, report: FairPlayReport):
        """Check 2: Is the truth being revealed too early?"""
        resolved_critical = [c for c in clues
                             if c.importance == ClueImportance.CRITICAL
                             and c.status == ClueStatus.RESOLVED]
        if total > 0 and resolved_critical:
            progress = current / total
            if progress < 0.7 and len(resolved_critical) >= len([c for c in clues if c.importance == ClueImportance.CRITICAL]) * 0.8:
                report.score -= 15
                report.checks.append({"check": "premature_reveal", "passed": False,
                    "issues": [f"核心线索在章节进度{progress:.0%}时已基本揭晓，过早"]})
                report.recommendations.append("延后部分核心线索的揭晓时间")
                return
        report.checks.append({"check": "premature_reveal", "passed": True, "issues": []})

    def _check_red_herring_balance(self, clues: List[Clue], report: FairPlayReport):
        """Check 3: Red herring count should be 20-40% of total clues."""
        total = len(clues)
        reds = [c for c in clues if c.importance == ClueImportance.RED_HERRING]
        if total == 0:
            report.checks.append({"check": "red_herring_balance", "passed": True, "issues": []})
            return
        ratio = len(reds) / total
        issues = []
        if ratio < 0.15 and total >= 5:
            issues.append(f"红鲱鱼比例过低 ({ratio:.0%})，建议增加到20%-40%")
            report.score -= 5
        elif ratio > 0.5:
            issues.append(f"红鲱鱼比例过高 ({ratio:.0%})，可能让读者感到被欺骗")
            report.score -= 10

        debunked_reds = [c for c in reds if c.status == ClueStatus.DEBUNKED]
        if len(reds) > 0 and len(debunked_reds) == 0 and len([c for c in clues if c.status == ClueStatus.RESOLVED]) > 0:
            issues.append("有红鲱鱼尚未被排除，但核心线索已破解")

        if issues:
            report.checks.append({"check": "red_herring_balance", "passed": False, "issues": issues})
        else:
            report.checks.append({"check": "red_herring_balance", "passed": True, "issues": []})

    def _check_hidden_information(self, clues: List[Clue], report: FairPlayReport):
        """Check 4: No 'hidden information' — clues known to narrator but hidden from reader."""
        all_descriptions = [c.description for c in clues]
        vague_count = sum(1 for d in all_descriptions if len(d) < 10)
        total = len(all_descriptions)
        if total > 0 and vague_count / total > 0.4:
            report.score -= 10
            report.checks.append({"check": "hidden_information", "passed": False,
                "issues": ["超过40%的线索描述过于模糊(<10字)，读者无法据此推理"]})
            report.recommendations.append("为关键线索添加更具体的描述，确保读者有公平推理的基础")
        else:
            report.checks.append({"check": "hidden_information", "passed": True, "issues": []})

    def _check_late_clues(self, clues: List[Clue], current: int,
                           total: int, report: FairPlayReport):
        """Check 5: No critical clues planted in the last 20% of the story."""
        if total == 0:
            report.checks.append({"check": "late_clues", "passed": True, "issues": []})
            return
        late_critical = [c for c in clues
                         if c.importance == ClueImportance.CRITICAL
                         and c.planted_chapter > 0
                         and c.planted_chapter > total * 0.8]
        if late_critical:
            report.score -= 20
            report.checks.append({"check": "late_clues", "passed": False,
                "issues": [f"核心线索在最后20%才埋设: {[c.description[:30] for c in late_critical]}"]})
            report.recommendations.append("将核心线索提前到故事前半部分埋设")
        else:
            report.checks.append({"check": "late_clues", "passed": True, "issues": []})

    def to_prompt(self, report: FairPlayReport) -> str:
        """Convert report to Writer instructions."""
        lines = ["【公平游戏检查】"]
        if report.passed:
            lines.append("✓ 通过 — 读者有公平机会推理真相")
        else:
            lines.append(f"✗ 未通过 (得分: {report.score}/100)")
            for r in report.recommendations:
                lines.append(f"  → {r}")
        for check in report.checks:
            status = "✓" if check["passed"] else "✗"
            lines.append(f"  {status} {check['check']}")
            for issue in check.get("issues", []):
                lines.append(f"    - {issue}")
        return "\n".join(lines)
