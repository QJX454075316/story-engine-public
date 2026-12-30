"""
MemoryRouter — V6.0 L0-L5 auto-routing memory retrieval.
"""

from typing import Dict, Any


class MemoryRouter:
    LAYERS = ["L0_working","L1_recent","L2_episode","L3_volume","L4_bible","L5_vector"]

    def route(self, query: str = "", chapter: int = 0, ctx: dict = None) -> dict:
        budget = {"L0":1500,"L1":800,"L2":500,"L3":300,"L4":200,"L5":0}
        if any(kw in query for kw in ["伏笔","回收","回忆"]):
            budget["L3"] += 300; budget["L5"] = 500
        if any(kw in query for kw in ["角色","性格"]):
            budget["L4"] += 300
        return budget

    def build_context(self, query: str = "", chapter: int = 0,
                      working_mem: Any = None, bible: Any = None,
                      recent: Any = None) -> str:
        budget = self.route(query, chapter); parts = []
        if working_mem and budget["L0"] > 0:
            ctx = getattr(working_mem, 'build_context', lambda: "")()
            if ctx: parts.append(ctx)
        if recent and budget["L1"] > 0:
            parts.append(f"【近期章节】(预算{budget['L1']})")
        if budget["L5"] > 0:
            parts.append(f"【向量检索】query={query[:50]}")
        return "\n".join(parts) if parts else ""
