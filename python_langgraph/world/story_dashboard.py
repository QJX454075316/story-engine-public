"""
StoryDashboard — V4.0 故事监控面板.
Real-time: plot, characters, conflicts, tension, foreshadowing, suspense.
"""

from typing import Dict, Any, List


class StoryDashboard:
    def build(self, chapter: int, target: int = 200, plot_pct: float = 0, arc_pct: float = 0,
              active_chars: int = 0, total_chars: int = 0,
              conflicts: list = None, tension_hist: list = None,
              foreshadow: dict = None, suspense_open: int = 0) -> dict:
        c = conflicts or []; t = tension_hist or []; f = foreshadow or {}
        pacing = "on_track"
        exp = min(1.0, chapter / max(1, target))
        if plot_pct - exp > 0.2: pacing = "rushing"
        elif plot_pct - exp < -0.15: pacing = "stalling"
        avg = sum(h.get("t", 50) for h in t[-5:]) / max(1, len(t[-5:])) if t else 50
        cliff = len(t) >= 3 and (t[-3].get("t", 50) - t[-1].get("t", 50)) > 3
        return {"chapter": chapter, "target": target,
                "plot": f"{plot_pct:.0%} [{pacing}]", "arc": f"{arc_pct:.0%}",
                "chars": f"{active_chars}/{total_chars}",
                "conflicts": f"{len([c for c in c if c.get('status','')!='resolved'])}个 压力{sum(c.get('escalation',5) for c in c)/max(1,len(c)):.1f}",
                "tension": f"{avg:.1f} {'⚠断崖' if cliff else '✓'}",
                "foreshadow": f"埋{f.get('total_planted',0)} 收{f.get('resolved',0)} 超期{f.get('overdue',0)} 债{f.get('debt_score',0)}",
                "suspense": f"{suspense_open}个"}

    def render(self, d: dict) -> str:
        return (f"════ Dashboard 第{d['chapter']}章/{d['target']}章 ════\n"
                f"  主线:{d['plot']} 弧线:{d['arc']} 角色:{d['chars']}\n"
                f"  冲突:{d['conflicts']} 张力:{d['tension']}\n"
                f"  伏笔:{d['foreshadow']} 悬念:{d['suspense']}\n"
                f"═══════════════════════════════")
