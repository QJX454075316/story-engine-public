"""
NarrativeHealth — V5.0 叙事健康系统.
Composite 0-100 score across 6 dimensions with grade.
"""

from typing import Dict, List, Any


class NarrativeHealth:
    # V6.5: 6-dim + auto-suggestions
    def assess(self, plot: float = 0, chars_active: int = 0, chars_total: int = 1,
               conflicts: int = 0, tension: float = 50, debt: int = 0,
               pacing: str = "on_track", world_active: int = 0) -> dict:
        ps = min(100, plot * 100)
        cs = min(100, (chars_active / max(1, chars_total)) * 100)
        cos = min(100, conflicts * 20)
        ts = tension if 30 <= tension <= 85 else max(0, 100 - abs(tension - 60) * 2)
        fs = max(0, 100 - debt * 5)
        pcs = {"on_track":100,"rushing":70,"stalling":40}.get(pacing, 80)
        ws = min(100, world_active * 15)
        comp = ps*.2 + cs*.15 + cos*.2 + ts*.15 + fs*.1 + pcs*.1 + ws*.1

        issues = []; suggestions = []
        if plot < 0.1: issues.append("主线不足"); suggestions.append("本章必须推进主线")
        if conflicts == 0: issues.append("无冲突"); suggestions.append("建议引入新冲突")
        if debt > 20: issues.append(f"伏笔债务{debt}"); suggestions.append("禁止新增伏笔,优先回收超期项")
        if pacing == "stalling": issues.append("停滞"); suggestions.append("建议加速节奏")
        if ts < 40: suggestions.append("张力偏低,建议增加危机/对抗")
        if fs < 30: suggestions.append("伏笔评分过低,建议安排伏笔回收")

        return {"composite":round(comp,1),"grade":"A" if comp>=80 else ("B" if comp>=60 else ("C" if comp>=40 else "D")),
                "dims":{"plot":round(ps,1),"character":round(cs,1),"conflict":round(cos,1),
                        "tension":round(ts,1),"foreshadow":round(fs,1),"pacing":round(pcs,1),"world":round(ws,1)},
                "issues":issues,"suggestions":suggestions[:3]}

    def build_dashboard(self, ch: int, r: dict) -> str:
        d = r["dims"]
        return (f"【Story Health·第{ch}章·{r['grade']}级·{r['composite']:.0f}分】\n"
                f"  主线{d['plot']:.0f} 角色{d['char']:.0f} 冲突{d['conflict']:.0f} 张力{d['tension']:.0f} 伏笔{d['foreshadow']:.0f} 节奏{d['pacing']:.0f}" +
                (f"\n  ⚠ {' '.join(r['issues'])}" if r['issues'] else ""))

    # V6.0: auto-alert system
    ALERTS = {
        "plot_stall": (15, "CRITICAL", "连续{0}章主线未推进"),
        "foreshadow_crisis": (10, "WARNING", "超期伏笔>{0}个"),
        "character_forgotten": (50, "INFO", "角色{0}章未出场"),
        "tension_cliff": (3, "WARNING", "张力连续{0}章下降>10点"),
        "pacing_rush": (30, "INFO", "主线超前>{0}%"),
    }

    def check_alerts(self, plot_stall_ch: int = 0, overdue_fs: int = 0,
                     char_gap: int = 0, tension_drop: int = 0,
                     pacing_gap: float = 0) -> List[dict]:
        alerts = []
        if plot_stall_ch >= 15: alerts.append({"level":"CRITICAL","msg":f"连续{plot_stall_ch}章主线未推进"})
        if overdue_fs > 10: alerts.append({"level":"WARNING","msg":f"超期伏笔{overdue_fs}个"})
        if char_gap > 50: alerts.append({"level":"INFO","msg":f"角色{char_gap}章未出场"})
        if tension_drop >= 3: alerts.append({"level":"WARNING","msg":f"张力连续{tension_drop}章下降"})
        if pacing_gap > 0.3: alerts.append({"level":"INFO","msg":f"主线超前{pacing_gap:.0%}"})
        return alerts

    def build_alert_context(self, alerts: List[dict]) -> str:
        if not alerts: return ""
        lines = ["【叙事预警】"]
        for a in alerts:
            icon = {"CRITICAL":"🔴","WARNING":"⚠","INFO":"ℹ"}.get(a["level"],"")
            lines.append(f"  {icon} [{a['level']}] {a['msg']}")
        return "\n".join(lines)
