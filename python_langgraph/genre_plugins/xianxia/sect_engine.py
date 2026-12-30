"""
Sect Engine — manages sect hierarchy, inter-sect relations, and resource distribution.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum


class SectRank(Enum):
    MORTAL = "凡级"       # 凡人宗门
    SPIRIT = "灵级"       # 修真宗门
    IMMORTAL = "仙级"     # 仙界宗门
    SAINT = "圣级"        # 圣地
    EMPEROR = "帝级"      # 帝统


class RelationType(Enum):
    ALLY = "盟友"
    VASSAL = "附属"
    RIVAL = "竞争"
    HOSTILE = "敌对"
    NEUTRAL = "中立"
    BLOOD_FEUD = "血仇"


@dataclass
class Sect:
    name: str
    rank: SectRank = SectRank.SPIRIT
    description: str = ""
    territory: str = ""
    founder: str = ""
    current_leader: str = ""
    elder_count: int = 0
    disciple_count: int = 0
    specialties: List[str] = field(default_factory=list)
    resources: Dict[str, int] = field(default_factory=dict)  # resource_name → quantity
    rivals: List[str] = field(default_factory=list)


@dataclass
class SectRelation:
    sect_a: str
    sect_b: str
    relation_type: RelationType
    history: str = ""
    tension: float = 0.5  # 0-1, 0=peaceful, 1=brink of war


class SectEngine:
    """Manages sect creation, hierarchy, and inter-sect dynamics."""

    RANK_HIERARCHY = {
        SectRank.EMPEROR: 5, SectRank.SAINT: 4, SectRank.IMMORTAL: 3,
        SectRank.SPIRIT: 2, SectRank.MORTAL: 1,
    }

    def __init__(self):
        self._sects: Dict[str, Sect] = {}
        self._relations: Dict[str, SectRelation] = {}

    def create_sect(self, name: str, rank: SectRank, **kwargs) -> Sect:
        sect = Sect(name=name, rank=rank, **kwargs)
        self._sects[name] = sect
        return sect

    def get_sect(self, name: str) -> Optional[Sect]:
        return self._sects.get(name)

    def list_sects(self, min_rank: Optional[SectRank] = None) -> List[Sect]:
        sects = list(self._sects.values())
        if min_rank:
            min_val = self.RANK_HIERARCHY[min_rank]
            sects = [s for s in sects if self.RANK_HIERARCHY[s.rank] >= min_val]
        return sorted(sects, key=lambda s: self.RANK_HIERARCHY[s.rank], reverse=True)

    def set_relation(self, sect_a: str, sect_b: str,
                     relation_type: RelationType, **kwargs):
        key = self._relation_key(sect_a, sect_b)
        rel = SectRelation(sect_a=sect_a, sect_b=sect_b,
                           relation_type=relation_type, **kwargs)
        self._relations[key] = rel

    def get_relation(self, sect_a: str, sect_b: str) -> Optional[SectRelation]:
        key = self._relation_key(sect_a, sect_b)
        return self._relations.get(key)

    def get_allies(self, sect_name: str) -> List[str]:
        allies = []
        for rel in self._relations.values():
            if rel.relation_type == RelationType.ALLY:
                if rel.sect_a == sect_name:
                    allies.append(rel.sect_b)
                elif rel.sect_b == sect_name:
                    allies.append(rel.sect_a)
        return allies

    def get_rivals(self, sect_name: str) -> List[str]:
        rivals = []
        for rel in self._relations.values():
            if rel.relation_type in (RelationType.RIVAL, RelationType.HOSTILE, RelationType.BLOOD_FEUD):
                if rel.sect_a == sect_name:
                    rivals.append(rel.sect_b)
                elif rel.sect_b == sect_name:
                    rivals.append(rel.sect_a)
        return rivals

    def get_vassals(self, sect_name: str) -> List[str]:
        vassals = []
        for rel in self._relations.values():
            if rel.relation_type == RelationType.VASSAL:
                if rel.sect_a == sect_name:
                    vassals.append(rel.sect_b)
        return vassals

    def compare_power(self, sect_a: str, sect_b: str) -> str:
        """Compare two sects' power. Returns '<', '>', '=', '?'."""
        a = self._sects.get(sect_a)
        b = self._sects.get(sect_b)
        if not a or not b:
            return "?"
        rank_a = self.RANK_HIERARCHY[a.rank]
        rank_b = self.RANK_HIERARCHY[b.rank]
        if rank_a > rank_b:
            return ">"
        elif rank_a < rank_b:
            return "<"
        total_a = a.elder_count * 10 + a.disciple_count
        total_b = b.elder_count * 10 + b.disciple_count
        if total_a > total_b * 1.2:
            return ">"
        elif total_b > total_a * 1.2:
            return "<"
        return "="

    def to_prompt(self) -> str:
        """Generate sect overview for WriterAgent."""
        if not self._sects:
            return ""
        lines = ["【宗门势力总览】"]
        for sect in self.list_sects():
            lines.append(f"  {sect.rank.value} {sect.name}: {sect.description[:40]}")
            lines.append(f"    掌门: {sect.current_leader} | 长老: {sect.elder_count} | 弟子: {sect.disciple_count}")
            allies = self.get_allies(sect.name)
            rivals = self.get_rivals(sect.name)
            if allies:
                lines.append(f"    盟友: {', '.join(allies[:3])}")
            if rivals:
                lines.append(f"    敌对: {', '.join(rivals[:3])}")
        return "\n".join(lines)

    @staticmethod
    def _relation_key(a: str, b: str) -> str:
        return "||".join(sorted([a, b]))
