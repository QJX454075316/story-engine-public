"""
DynamicTokenAllocator — V4.0 动态Token分配器.
Context-sensitive budget allocation based on chapter type.
"""

from typing import Dict

PROFILES = {
    "climax":      {"character":0.20,"conflict":0.40,"plot":0.30,"world":0.10},
    "world_build": {"character":0.15,"conflict":0.10,"world":0.50,"suspense":0.15,"plot":0.10},
    "emotional":   {"character":0.45,"relationship":0.30,"plot":0.10,"world":0.10,"conflict":0.05},
    "action":      {"conflict":0.40,"plot":0.30,"character":0.15,"dialogue":0.10,"world":0.05},
    "revelation":  {"plot":0.35,"suspense":0.30,"character":0.15,"conflict":0.10,"world":0.10},
}
DEFAULT = {"character":0.25,"conflict":0.20,"plot":0.25,"world":0.15,"dialogue":0.10,"suspense":0.05}


class DynamicTokenAllocator:
    def __init__(self, total: int = 8000):
        self.total = total

    def allocate(self, ch_type: str = "default") -> Dict[str, int]:
        p = PROFILES.get(ch_type, DEFAULT)
        return {k: int(self.total * v) for k, v in p.items()}

    def detect_type(self, tension: float = 50, pressure: float = 0,
                    stage_obj: dict = None) -> str:
        if tension > 80: return "climax"
        if pressure > 0.7: return "action"
        if stage_obj and any(kw in stage_obj.get("objective","") for kw in ["揭示","发现","真相"]):
            return "revelation"
        if tension < 30 and pressure < 0.3: return "world_build"
        return "default"
