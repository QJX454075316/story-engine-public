"""
ContextScorer — V5.0 动态上下文评分.
Replaces fixed p0-p4 with dynamic: relevance*0.3+recency*0.2+plot*0.25+conflict*0.15+emotion*0.1
"""

from typing import Dict, List, Any


class ContextScorer:
    def score(self, item: dict, ctx: dict) -> float:
        rel = self._relevance(item, ctx)
        rec = self._recency(item, ctx)
        plot = item.get("plot_weight", item.get("importance", 5)) / 10.0
        conflict = 0.9 if item.get("node_type","") in ("conflict","escalation") else (0.5 if item.get("node_type")=="foreshadow" else 0.3)
        emotion = 0.7 if item.get("emotional_impact") else 0.3
        return rel * 0.3 + rec * 0.2 + plot * 0.25 + conflict * 0.15 + emotion * 0.1

    def _relevance(self, item: dict, ctx: dict) -> float:
        stage = ctx.get("plot_stage", {})
        if not stage: return 0.5
        if item.get("name","") in stage.get("objective",""): return 1.0
        return 0.3

    def _recency(self, item: dict, ctx: dict) -> float:
        current = ctx.get("chapter", 1)
        last = item.get("last_chapter", item.get("chapter", current))
        return max(0.05, 1.0 - max(0, current - last) * 0.05)

    def rank(self, items: list, ctx: dict) -> list:
        for i in items: i["_score"] = self.score(i, ctx)
        return sorted(items, key=lambda x: -x.get("_score", 0))

    def select(self, items: list, ctx: dict, budget: int = 8000) -> list:
        ranked = self.rank(items, ctx)
        sel, tokens = [], 0
        for i in ranked:
            est = len(i.get("content","")) // 2
            if tokens + est > budget: break
            sel.append(i); tokens += est
        return sel
