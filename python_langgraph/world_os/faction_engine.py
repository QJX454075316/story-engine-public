"""Faction state tracking for the optional World OS runtime."""

from dataclasses import dataclass
from typing import Dict


@dataclass
class Faction:
    id: str
    name: str
    territory: int = 1
    strength: int = 50

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "territory": self.territory,
            "strength": self.strength,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Faction":
        return cls(
            id=str(data.get("id") or ""),
            name=str(data.get("name") or data.get("id") or "未命名势力"),
            territory=int(data.get("territory") or 0),
            strength=int(data.get("strength") or 0),
        )


class FactionEngine:
    """Small deterministic faction model used by chapter post-processing."""

    def __init__(self, factions: Dict[str, Faction] | None = None):
        self.factions: Dict[str, Faction] = factions or {}

    def add(self, faction_id: str, name: str = "", territory: int = 1, strength: int = 50) -> Faction:
        faction_id = str(faction_id or "").strip()
        if not faction_id:
            raise ValueError("faction_id required")
        faction = Faction(
            id=faction_id,
            name=name or faction_id,
            territory=int(territory or 0),
            strength=int(strength or 0),
        )
        self.factions[faction_id] = faction
        return faction

    def get(self, faction_id: str) -> Faction | None:
        return self.factions.get(str(faction_id or ""))

    def build_context(self) -> str:
        if not self.factions:
            return ""
        lines = ["【势力状态】"]
        for faction in self.factions.values():
            lines.append(
                f"- {faction.name}: 领地 {faction.territory}, 强度 {faction.strength}"
            )
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"factions": {key: value.to_dict() for key, value in self.factions.items()}}

    @classmethod
    def from_dict(cls, data: dict) -> "FactionEngine":
        raw = data.get("factions") if isinstance(data, dict) else {}
        factions = {}
        if isinstance(raw, dict):
            for key, value in raw.items():
                if isinstance(value, dict):
                    item = dict(value)
                    item.setdefault("id", key)
                    factions[key] = Faction.from_dict(item)
        return cls(factions)
