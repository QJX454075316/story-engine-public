"""
Character Core — unified character definitions for Story Engine v6.
Consolidates Character, static settings, personality profiles, and CharacterProfile.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field

# ============================================================
# Re-exports from character.py (canonical location for now)
# ============================================================
from .character import (
    Character, StaticSetting, PersonalityProfile, PersonalityTrait,
    Relationship, RelationshipNetwork,
)


# ============================================================
# CharacterProfile — core personality model (moved from character_profile.py)
# ============================================================

@dataclass
class CharacterProfile:
    """v6 core personality model for a character."""

    name: str
    values: List[str] = field(default_factory=list)        # 核心价值观
    fears: List[str] = field(default_factory=list)          # 深层恐惧
    desires: List[str] = field(default_factory=list)        # 核心欲望
    weaknesses: List[str] = field(default_factory=list)     # 致命弱点
    habits: List[str] = field(default_factory=list)         # 行为习惯

    role: str = ""
    archetype: str = ""
    backstory: str = ""
    speech_style: str = ""
    # V2.1: lifecycle metadata
    tier: str = "E"
    status: str = "active"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "values": self.values,
            "fears": self.fears,
            "desires": self.desires,
            "weaknesses": self.weaknesses,
            "habits": self.habits,
            "role": self.role,
            "archetype": self.archetype,
            "backstory": self.backstory,
            "speech_style": self.speech_style,
            "tier": self.tier,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterProfile":
        return cls(
            name=d.get("name", ""),
            values=d.get("values", []),
            fears=d.get("fears", []),
            desires=d.get("desires", []),
            weaknesses=d.get("weaknesses", []),
            habits=d.get("habits", []),
            role=d.get("role", ""),
            archetype=d.get("archetype", ""),
            backstory=d.get("backstory", ""),
            speech_style=d.get("speech_style", ""),
            tier=d.get("tier", "E"),
            status=d.get("status", "active"),
        )

    @classmethod
    def from_legacy_character(cls, character) -> "CharacterProfile":
        """Bridge: convert a legacy Character object into a v6 CharacterProfile."""
        s = character.static if hasattr(character, 'static') else character
        personality = getattr(s, 'personality', '')
        name = getattr(s, 'name', '') or getattr(character, 'id', '')

        positive_traits = ["勇敢", "善良", "正直", "忠诚", "智慧", "坚韧", "果断", "诚实"]
        negative_traits = ["懦弱", "贪婪", "自私", "残忍", "犹豫", "自卑", "暴躁", "冷漠"]
        fear_traits = ["胆小", "恐惧", "害怕", "担忧"]

        values = [t for t in positive_traits if t in personality]
        weaknesses = [t for t in negative_traits if t in personality]
        fears = [t for t in fear_traits if t in personality]

        return cls(
            name=name,
            values=values,
            fears=fears,
            desires=[getattr(s, 'goals', '')] if getattr(s, 'goals', '') else [],
            weaknesses=weaknesses,
            role=getattr(s, 'identity', ''),
            backstory=getattr(s, 'background', ''),
            speech_style=getattr(s, 'speech_style', ''),
            tier=getattr(character, 'tier', 'E'),
            status=getattr(character, 'status', 'active'),
        )

    def to_prompt(self) -> str:
        lines = [f"【{self.name}】"]
        if self.role:
            lines.append(f"身份: {self.role}")
        if self.archetype:
            lines.append(f"原型: {self.archetype}")
        if self.values:
            lines.append(f"核心价值观: {', '.join(self.values)}")
        if self.fears:
            lines.append(f"深层恐惧: {', '.join(self.fears)}")
        if self.desires:
            lines.append(f"核心欲望: {', '.join(self.desires)}")
        if self.weaknesses:
            lines.append(f"致命弱点: {', '.join(self.weaknesses)}")
        if self.habits:
            lines.append(f"行为习惯: {', '.join(self.habits)}")
        if self.speech_style:
            lines.append(f"说话风格: {self.speech_style}")
        if self.backstory:
            lines.append(f"背景: {self.backstory[:200]}")
        return "\n".join(lines)

    def get_conflict_tendency(self) -> str:
        weakness_set = set(w.lower() for w in self.weaknesses)
        value_set = set(v.lower() for v in self.values)
        if any(w in weakness_set for w in ["懦弱", "胆小", "逃避", "cowardice"]):
            return "avoid"
        if any(w in weakness_set for w in ["冲动", "鲁莽", "impetuous", "reckless"]):
            return "confront"
        if any(w in value_set for w in ["正义", "公平", "justice", "honor"]):
            return "confront"
        if any(w in weakness_set for w in ["狡诈", "欺骗", "deceit", "cunning"]):
            return "manipulate"
        if any(w in value_set for w in ["智慧", "耐心", "wisdom", "patience"]):
            return "observe"
        if any(w in weakness_set for w in ["犹豫", "优柔寡断", "indecision"]):
            return "compromise"
        return "observe"

    def get_moral_alignment(self) -> str:
        value_set = set(v.lower() for v in self.values)
        weakness_set = set(w.lower() for w in self.weaknesses)
        good_signals = value_set & {"正义", "善良", "勇气", "牺牲", "justice", "compassion", "honor", "loyalty"}
        bad_signals = weakness_set & {"残忍", "贪婪", "自私", "cruelty", "greed", "selfishness"}
        if good_signals and not bad_signals:
            return "heroic"
        elif bad_signals and not good_signals:
            return "villain"
        elif good_signals and bad_signals:
            return "antihero"
        return "neutral"

