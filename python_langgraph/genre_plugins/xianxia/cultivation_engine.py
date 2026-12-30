"""
Cultivation Engine — manages cultivation realm progression, techniques, and breakthroughs.
Core systems for xianxia novel writing.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum


class RealmTier(Enum):
    MORTAL = "mortal"       # 凡人阶段
    FOUNDATION = "foundation"  # 筑基阶段
    CORE = "core"           # 核心阶段
    TRANSCENDENT = "transcendent"  # 超脱阶段
    IMMORTAL = "immortal"   # 仙阶


@dataclass
class CultivationRealm:
    name: str
    tier: RealmTier
    level: int             # 1-8 in standard system
    description: str
    lifespan_years: int = 100
    power_multiplier: float = 1.0  # relative to mortal baseline
    breakthrough_requirements: List[str] = field(default_factory=list)
    typical_resources: List[str] = field(default_factory=list)


DEFAULT_REALMS = [
    CultivationRealm("炼气期", RealmTier.MORTAL, 1,
                     "感应天地灵气，引气入体，淬炼肉身", 120, 1.0,
                     ["灵根觉醒", "引气入体"], ["灵石", "聚气丹"]),
    CultivationRealm("筑基期", RealmTier.FOUNDATION, 2,
                     "筑就道基，灵气固化，神识初开", 200, 3.0,
                     ["筑就道基", "神识开启"], ["筑基丹", "中品灵石"]),
    CultivationRealm("金丹期", RealmTier.CORE, 3,
                     "凝结金丹，法力质变，可御空飞行", 500, 10.0,
                     ["金丹凝结", "心魔劫"], ["结金丹", "上品灵石", "道韵石"]),
    CultivationRealm("元婴期", RealmTier.CORE, 4,
                     "金丹化婴，元神初成，可元婴出窍", 1000, 30.0,
                     ["元婴化形", "天劫初降"], ["化婴丹", "极品灵石", "天地灵物"]),
    CultivationRealm("化神期", RealmTier.TRANSCENDENT, 5,
                     "元神大成，可分化神识，一念万里", 3000, 100.0,
                     ["元神大成", "神魂劫"], ["化神丹", "仙石", "大道碎片"]),
    CultivationRealm("合体期", RealmTier.TRANSCENDENT, 6,
                     "元神与肉身完美合一，实力飞跃", 8000, 300.0,
                     ["元神肉身合一", "道心劫"], ["合体丹", "仙脉之源"]),
    CultivationRealm("大乘期", RealmTier.IMMORTAL, 7,
                     "距飞升一步之遥，掌握法则之力", 20000, 1000.0,
                     ["法则感悟", "大天劫"], ["渡劫丹", "天地法则"]),
    CultivationRealm("飞升/真仙", RealmTier.IMMORTAL, 8,
                     "渡过天劫，飞升仙界，从此超凡入圣", 100000, 5000.0,
                     ["渡过最终天劫", "因果了结"], ["飞升台", "仙界接引"]),
]


@dataclass
class Technique:
    name: str
    grade: str           # 凡/灵/仙/圣/帝
    element: str = ""    # 金/木/水/火/土/风/雷/光/暗
    description: str = ""
    min_realm_level: int = 1
    mastery: float = 0.0  # 0.0 - 1.0


class CultivationEngine:
    """Manages character cultivation progression."""

    def __init__(self):
        self._realms: List[CultivationRealm] = list(DEFAULT_REALMS)
        self._character_realms: Dict[str, int] = {}   # character_name → realm_level
        self._techniques: Dict[str, List[Technique]] = {}  # character_name → techniques

    def get_realm(self, level: int) -> Optional[CultivationRealm]:
        for r in self._realms:
            if r.level == level:
                return r
        return None

    def get_realm_by_name(self, name: str) -> Optional[CultivationRealm]:
        for r in self._realms:
            if name in r.name:
                return r
        return None

    def set_character_realm(self, name: str, level: int):
        self._character_realms[name] = max(1, min(level, len(self._realms)))

    def get_character_realm(self, name: str) -> Optional[CultivationRealm]:
        level = self._character_realms.get(name, 1)
        return self.get_realm(level)

    def can_breakthrough(self, name: str) -> bool:
        """Check if character has met basic breakthrough conditions."""
        current_level = self._character_realms.get(name, 1)
        if current_level >= len(self._realms):
            return False
        # In a real implementation, this would check accumulated resources and comprehension.
        # For the writing engine, we return True if it's not the max level.
        return True

    def breakthrough(self, name: str) -> Optional[CultivationRealm]:
        """Attempt a breakthrough. Returns the new realm if successful."""
        if not self.can_breakthrough(name):
            return None
        current_level = self._character_realms.get(name, 1)
        new_level = current_level + 1
        self._character_realms[name] = new_level
        return self.get_realm(new_level)

    def add_technique(self, character: str, technique: Technique):
        if character not in self._techniques:
            self._techniques[character] = []
        self._techniques[character].append(technique)

    def get_techniques(self, character: str) -> List[Technique]:
        return self._techniques.get(character, [])

    def get_usable_techniques(self, character: str) -> List[Technique]:
        """Only techniques the character has realm for."""
        realm_level = self._character_realms.get(character, 1)
        return [t for t in self.get_techniques(character) if t.min_realm_level <= realm_level]

    def power_level(self, character: str) -> float:
        realm = self.get_character_realm(character)
        if not realm:
            return 1.0
        tech_bonus = sum(t.mastery * 0.1 for t in self.get_techniques(character))
        return realm.power_multiplier * (1.0 + tech_bonus)

    def get_realm_gap(self, char_a: str, char_b: str) -> int:
        """Return the realm level difference between two characters."""
        level_a = self._character_realms.get(char_a, 1)
        level_b = self._character_realms.get(char_b, 1)
        return level_a - level_b

    def to_prompt(self, character: str) -> str:
        """Generate cultivation status for WriterAgent."""
        realm = self.get_character_realm(character)
        if not realm:
            return ""
        lines = [f"【{character} 修炼状态】"]
        lines.append(f"  境界: {realm.name} (第{realm.level}境)")
        lines.append(f"  寿元: {realm.lifespan_years}年")
        techniques = self.get_usable_techniques(character)
        if techniques:
            lines.append("  功法:")
            for t in techniques:
                lines.append(f"    - {t.name} [{t.grade}级] 熟练度: {t.mastery:.0%}")
        next_realm = self.get_realm(realm.level + 1)
        if next_realm:
            lines.append(f"  下一境界: {next_realm.name}")
            if next_realm.breakthrough_requirements:
                lines.append(f"  突破条件: {', '.join(next_realm.breakthrough_requirements)}")
        return "\n".join(lines)
