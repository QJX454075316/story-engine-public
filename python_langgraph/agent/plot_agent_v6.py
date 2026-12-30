"""PlotAgent V6 — 主线/冲突/悬念/伏笔."""

class PlotAgentV6:
    def plan(self, chapter: int, ctx: dict = None) -> dict:
        plan = {"chapter":chapter,"focus":[],"warnings":[]}
        try:
            from ..world.story_graph import StoryGraphEngine, StoryRuntime
            g = StoryGraphEngine(); rt = StoryRuntime(g)
            t = rt.tick(chapter,[])
            if t: plan["focus"] = [n.title for n in t]
            o = rt.check_deadlines(chapter)
            if o: plan["warnings"] = [f"超期:{n.title}" for n in o]
        except Exception: pass
        return plan

    def build_context(self, p: dict) -> str:
        lines = ["【PlotAgent】"]
        if p.get("focus"): lines.append(f"  推进: {', '.join(p['focus'])}")
        if p.get("warnings"): lines.append(f"  ⚠ {', '.join(p['warnings'])}")
        return "\n".join(lines) if len(lines) > 1 else ""
