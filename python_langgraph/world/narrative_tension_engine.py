"""
NarrativeTensionEngine — V4.0 叙事张力引擎.
Tracks tension curve, detects cliffs, suggests adjustments.
"""

from typing import Dict, List, Any


class NarrativeTensionEngine:
    def __init__(self):
        self._history: List[Dict[str, float]] = []

    def record_chapter(self, ch: int, tension: float, danger: float = 0,
                       conflict: float = 0, emotion: float = 0, suspense: float = 0):
        self._history.append({"ch":ch,"t":tension,"d":danger,"c":conflict,"e":emotion,"s":suspense})
        if len(self._history) > 100: self._history = self._history[-100:]

    def detect_cliff(self) -> dict:
        if len(self._history) < 3: return {"cliff":False}
        vals = [h["t"] for h in self._history[-3:]]
        drop = vals[0] - vals[-1]
        if drop > 3.0:
            return {"cliff":True,"drop":drop,"from":vals[0],"to":vals[-1],
                    "advice":f"张力断崖{drop:.1f}，建议增加冲突/悬念"}
        return {"cliff":False,"trend":"stable" if abs(drop)<1 else ("rising" if drop<0 else "falling")}

    def get_trend(self, n: int = 5) -> str:
        if len(self._history) < n: return "insufficient"
        vals = [h["t"] for h in self._history[-n:]]
        d = vals[-1] - vals[0]
        return "rising" if d > 1 else ("falling" if d < -1 else "stable")

    def build_context(self) -> str:
        cliff = self.detect_cliff()
        if cliff["cliff"]:
            return f"【张力警告】{cliff['advice']} ({cliff['from']:.0f}→{cliff['to']:.0f})"
        if self.get_trend() == "falling":
            return "【张力提醒】最近5章张力下降，建议本章安排冲突升级或悬念揭示"
        return ""

    def suggest_tension(self, ch: int, target: int = 200) -> float:
        p = ch / max(1, target)
        if p < 0.15: return 50 + p * 100
        elif p < 0.6: return 65 + (p - 0.15) * 40
        elif p < 0.85: return 80 + (p - 0.6) * 50
        else: return 90
