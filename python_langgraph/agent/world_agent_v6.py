"""WorldAgent V6 — 世界模拟/势力/经济."""

class WorldAgentV6:
    def simulate(self, ch: int, events: list = None) -> dict:
        try:
            from ..world_os.world_simulator import WorldSimulator
            return WorldSimulator().simulate(ch, events or [])
        except Exception: return {"chapter":ch,"changes":[]}

    def build_context(self, s: dict) -> str:
        c = s.get("changes",[]); return ("【WorldAgent】"+"; ".join(c)) if c else ""
