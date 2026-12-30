"""EditorAgent V6 — 质量检查/一致性/节奏."""

class EditorAgent:
    def check(self, draft: str = "", **kw) -> dict:
        issues = []
        if draft and len(draft) < 500: issues.append("篇幅不足")
        try:
            from ..world.narrative_health import NarrativeHealth
            h = NarrativeHealth().assess()
            if h["grade"] in ("C","D"): issues.append(f"健康:{h['grade']}")
        except Exception: pass
        return {"passed":not issues,"issues":issues,"score":max(0,100-len(issues)*15)}

    def build_context(self, r: dict) -> str:
        return ("【EditorAgent】\n"+"\n".join(f"  ✗ {i}" for i in r["issues"])) if not r["passed"] else ""
