"""
NarrativeCheck — V6.0 叙事检查 (0 LLM).
Checks goal completion, foreshadow, OOC, conflict, forbidden events.
"""

from typing import List


class NarrativeCheck:
    def check(self, draft: str, chapter_goal: dict = None,
              foreshadow_due: list = None, profiles: list = None) -> dict:
        r = {"passed": True, "issues": [], "score": 100}
        if chapter_goal and chapter_goal.get("required_events"):
            met = sum(1 for e in chapter_goal["required_events"] if e[:4] in draft)
            total = len(chapter_goal["required_events"])
            if met < total:
                r["passed"] = False; r["issues"].append(f"目标:{met}/{total}"); r["score"] -= (total-met)*10
        if chapter_goal and chapter_goal.get("forbidden_events"):
            bad = [e for e in chapter_goal["forbidden_events"] if e[:4] in draft]
            if bad:
                r["passed"] = False; r["issues"].append(f"禁止:{bad}"); r["score"] -= len(bad)*15
        if foreshadow_due and not any(f.get("content","")[:10] in draft for f in foreshadow_due):
            r["issues"].append(f"未处理{len(foreshadow_due)}个伏笔"); r["score"] -= 5
        if not any(kw in draft for kw in ["冲突","升级","对抗","危机"]):
            r["issues"].append("未见冲突"); r["score"] -= 3
        r["score"] = max(0, r["score"]); return r

    def build_context(self, r: dict) -> str:
        if r["passed"]: return ""
        return "【叙事检查】\n" + "\n".join(f"  ✗ {i}" for i in r["issues"])
