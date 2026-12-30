"""
PacingEngine — V4.0 节奏控制.
Detects plot rushing/stalling by comparing chapter vs plot progress.
"""

from typing import Dict, Any


class PacingEngine:
    def __init__(self, target_chapters: int = 200):
        self.target = target_chapters

    def analyze(self, ch: int, plot_pct: float, arc_pct: float = 0.0) -> Dict[str, Any]:
        expected = min(1.0, ch / max(1, self.target))
        gap = plot_pct - expected
        if gap > 0.2:   status, advice = "rushing", f"主线超前{gap:.0%}，建议增加支线/角色发展"
        elif gap < -0.15: status, advice = "stalling", f"主线滞后{abs(gap):.0%}，本章必须推进主线"
        else:            status, advice = "on_track", "节奏正常"
        return {"status":status,"gap":gap,"chapter":ch,"target":self.target,
                "plot_completion":plot_pct,"expected":expected,"advice":advice}

    def build_context(self, r: dict) -> str:
        if r["status"] == "on_track": return ""
        icon = "⚠" if r["status"] == "rushing" else "🔴"
        return f"【节奏{icon}】{r['advice']} (第{r['chapter']}/{r['target']}章, 主线{r['plot_completion']:.0%})"
