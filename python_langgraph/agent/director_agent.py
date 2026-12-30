"""
DirectorAgent — V6.0 总监Agent.
Orchestrates Plot/Character/World/Editor agents → DirectorDecision.
"""

from typing import Any


class DirectorAgent:
    def __init__(self):
        self.plot = None; self.char = None; self.world = None; self.edit = None

    def register(self, name: str, agent: Any):
        setattr(self, name, agent)

    def direct(self, chapter: int, context: dict) -> dict:
        plan = {"chapter": chapter, "priority": [], "warnings": [], "world": ""}
        try:
            from ..agent.plot_agent_v6 import PlotAgentV6
            pa = PlotAgentV6(); p = pa.plan(chapter, context)
            plan["plot_focus"] = p.get("focus", [])
            plan["plot_warnings"] = p.get("warnings", [])
        except Exception: pass
        try:
            from ..world.story_graph import StoryGraphEngine
            plan["plot"] = StoryGraphEngine().build_context()[:200]
            plan["priority"].append("主线推进")
        except Exception: pass
        try:
            from ..agent.world_agent_v6 import WorldAgentV6
            wa = WorldAgentV6(); ws = wa.simulate(chapter)
            plan["world"] = wa.build_context(ws)[:200]
        except Exception: pass
        try:
            from ..world.narrative_health import NarrativeHealth
            r = NarrativeHealth().assess()
            if r["grade"] in ("C","D"): plan["warnings"].append(f"Health:{r['grade']}")
        except Exception: pass
        return plan

    def build_directive(self, plan: dict) -> str:
        lines = ["【Director指令】"]
        if plan.get("priority"): lines.append(f"  优先级: {', '.join(plan['priority'])}")
        if plan.get("warnings"): lines.append(f"  ⚠ {', '.join(plan['warnings'])}")
        return "\n".join(lines)
