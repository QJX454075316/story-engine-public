"""WorldSimulator — V6.0 世界模拟器. Each chapter: simulate faction changes."""

from datetime import datetime
from pathlib import Path
from typing import List
from dataclasses import dataclass, field
from .faction_engine import FactionEngine


@dataclass
class WorldEvent:
    id: str; title: str; faction: str = ""
    importance: float = 0.5; effects: List[str] = field(default_factory=list)
    def to_dict(self) -> dict: return self.__dict__

class WorldSimulator:
    SCHEMA_VERSION = "1.0"

    def __init__(self):
        self.factions = FactionEngine(); self._chapter: int = 0
        from .economy_engine import EconomyEngine
        from .technology_engine import TechnologyEngine
        from .world_events import WorldEvents
        self.economy = EconomyEngine()
        self.technology = TechnologyEngine()
        self.events = WorldEvents()

    def simulate(self, chapter: int, events: List[dict] = None) -> dict:
        self._chapter = chapter; changes = []
        for ev in (events or []):
            if ev.get("type") == "faction_expanded":
                f = self.factions.get(ev.get("faction_id",""))
                if f: f.territory += 1; f.strength = min(100, f.strength + 10); changes.append(f"{f.name}扩张")
            if ev.get("type") == "resource_depleted":
                self.economy.consume(ev.get("resource",""), 10)
            if ev.get("type") == "tech_breakthrough":
                self.technology.advance(ev.get("tech",""), 20)
            if ev.get("type") in ("war","plague","discovery","disaster"):
                self.events.trigger(ev["type"], chapter, ev.get("detail",""))
        return {"chapter":chapter,"changes":changes,"snapshot":self.build_context()}

    def build_context(self) -> str:
        parts = [self.factions.build_context(), self.economy.build_context(),
                 self.technology.build_context(), self.events.build_context()]
        return "\n".join(p for p in parts if p)

    def to_dict(self) -> dict:
        return {
            "schema_version": self.SCHEMA_VERSION,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "factions": self.factions.to_dict(),
            "economy": self.economy.to_dict(),
            "technology": self.technology.to_dict(),
            "events": self.events.to_dict(),
            "chapter": self._chapter,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "WorldSimulator":
        s = cls(); s._chapter = d.get("chapter",0)
        from .economy_engine import EconomyEngine
        from .technology_engine import TechnologyEngine
        from .world_events import WorldEvents
        s.factions = FactionEngine.from_dict(d.get("factions",{}))
        s.economy = EconomyEngine.from_dict(d.get("economy",{}))
        s.technology = TechnologyEngine.from_dict(d.get("technology",{}))
        s.events = WorldEvents.from_dict(d.get("events",{}))
        return s

    @classmethod
    def path_for(cls, work_path: str | Path) -> Path:
        return Path(work_path).expanduser() / ".novel" / "world_os.json"

    @classmethod
    def load(cls, work_path: str | Path) -> "WorldSimulator":
        path = cls.path_for(work_path)
        try:
            if path.exists():
                import json
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return cls.from_dict(data)
        except Exception:
            pass
        return cls()

    def save(self, work_path: str | Path) -> None:
        from ..core.storage import write_file

        write_file(self.path_for(work_path), self.to_dict())
