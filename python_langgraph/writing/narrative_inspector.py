"""
NarrativeInspector — V6.5 叙事检查器.
Unifies SelfCritic+NarrativeCheck: Draft→Inspector→RepairAgent→Refine
"""

from typing import Dict, List
from dataclasses import dataclass


@dataclass
class Issue:
    type: str; severity: str; description: str; suggestion: str = ""


class NarrativeInspector:
    FORBIDDEN = ["内力","真气","丹田","经脉","武功","法术","魔法","修仙","妖魔","宗门"]

    def inspect(self, draft: str, chapter_goal: dict = None) -> dict:
        issues: List[Issue] = []

        if len(draft) < 500: issues.append(Issue("length","critical",f"篇幅不足({len(draft)}字)","扩展至500+字"))
        if len(draft) < 100: issues.append(Issue("length","critical","严重不足","重新生成"))

        found = [w for w in self.FORBIDDEN if w in draft]
        if found: issues.append(Issue("genre","high",f"禁用词:{found}","替换为科技/基因术语"))

        if chapter_goal and chapter_goal.get("required_events"):
            met = sum(1 for e in chapter_goal["required_events"] if e[:4] in draft)
            if met < len(chapter_goal["required_events"]):
                issues.append(Issue("goal","high",f"目标:{met}/{len(chapter_goal['required_events'])}","补充缺失"))

        if chapter_goal and chapter_goal.get("forbidden_events"):
            bad = [e for e in chapter_goal["forbidden_events"] if e[:4] in draft]
            if bad: issues.append(Issue("forbidden","critical",f"禁止事件:{bad}","移除"))

        if not any(kw in draft for kw in ["冲突","升级","对抗","危机"]):
            issues.append(Issue("conflict","medium","未见冲突升级","增加对抗场景"))

        paragraphs = [p for p in draft.split("\n") if len(p)>20]
        if len(paragraphs)>=4 and len(set(paragraphs[-4:]))<3:
            issues.append(Issue("repetition","low","段落重复","精修避免重复"))

        score = max(0, 100 - sum({"critical":25,"high":15,"medium":8,"low":3}.get(i.severity,5) for i in issues))
        return {"score":score,"issues":issues,
                "passed":not any(i.severity in ("critical","high") for i in issues),
                "needs_refine":score<80}

    def build_context(self, r: dict) -> str:
        if r["passed"]: return ""
        lines = ["【Inspector — 需修复】"]
        for i in r["issues"]:
            icon = {"critical":"🔴","high":"⚠","medium":"●","low":"○"}.get(i.severity,"")
            lines.append(f"  {icon} [{i.type}] {i.description}")
            if i.suggestion: lines.append(f"     → {i.suggestion}")
        return "\n".join(lines)
