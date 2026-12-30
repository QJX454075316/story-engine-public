"""
Power System — validates magic/power consistency for Western fantasy novels.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


MAGIC_LEVELS = ["学徒", "初级法师", "中级法师", "高级法师", "大法师", "贤者", "传奇"]
ELEMENTS = ["火", "水", "风", "土", "光", "暗", "雷", "冰", "自然", "时空"]
RACES = ["人类", "精灵", "矮人", "兽人", "龙族", "亡灵", "天使", "恶魔", "半身人", "妖精"]


@dataclass
class MagicSpell:
    name: str
    element: str = "无"
    level_required: int = 1
    mana_cost: int = 10
    casting_time: str = "1回合"
    description: str = ""
    side_effects: List[str] = field(default_factory=list)
    forbidden: bool = False

    def can_cast(self, caster_level: int, current_mana: int) -> bool:
        return caster_level >= self.level_required and current_mana >= self.mana_cost


class PowerSystem:
    """Validates magic power scaling in fantasy writing."""

    def __init__(self):
        self._spells: Dict[str, MagicSpell] = {}
        self._character_power: Dict[str, dict] = {}

    def set_character_power(self, name: str, magic_level: int,
                            mana_max: int = 100, mana_current: int = None,
                            affinities: List[str] = None) -> None:
        self._character_power[name] = {
            "level": max(1, min(7, magic_level)),
            "mana_max": mana_max,
            "mana_current": mana_current if mana_current is not None else mana_max,
            "affinities": affinities or [],
        }

    def get_character_level(self, name: str) -> int:
        return self._character_power.get(name, {}).get("level", 1)

    def check_spell_cast(self, caster: str, spell: MagicSpell) -> List[str]:
        issues = []
        if caster not in self._character_power:
            issues.append(f"{caster} 未设定魔法等级")
            return issues
        cp = self._character_power[caster]
        if cp["level"] < spell.level_required:
            issues.append(f"{caster}(Lv{cp['level']}) 施放 {spell.name}(需Lv{spell.level_required})--等级不足")
        if cp["mana_current"] < spell.mana_cost:
            issues.append(f"{caster} 魔力不足({cp['mana_current']}/{spell.mana_cost})")
        if spell.element != "无" and cp["affinities"] and spell.element not in cp["affinities"]:
            issues.append(f"{caster} 无{spell.element}亲和力，使用该系魔法应有额外代价或解释")
        return issues

    def check_power_gap(self, char_a: str, char_b: str) -> str:
        la = self.get_character_level(char_a)
        lb = self.get_character_level(char_b)
        gap = abs(la - lb)
        if gap == 0:
            return "势均力敌"
        elif gap == 1:
            return "略占优势"
        elif gap == 2:
            return "明显优势--劣势方需借助环境/道具/计谋才有机会"
        elif gap <= 4:
            return "碾压级差距--劣势方正面交锋几乎不可能获胜"
        return "天堑--完全不在一个量级"

    def check_racial_logic(self, race: str, action: str) -> List[str]:
        racial_traits = {
            "精灵": {"traits": ["敏捷", "魔力亲和", "长寿"], "taboos": ["污染自然", "背叛同族"]},
            "矮人": {"traits": ["锻造", "坚韧", "固执"], "taboos": ["背弃誓言", "使用魔法"]},
            "龙族": {"traits": ["力量", "魔力", "威严"], "taboos": ["臣服人类", "放弃财宝"]},
            "亡灵": {"traits": ["不死", "诅咒", "记忆"], "taboos": ["接触圣光", "获得生命"]},
        }
        if race not in racial_traits:
            return []
        issues = []
        for taboo in racial_traits[race]["taboos"]:
            if taboo in action and "例外" not in action and "特殊" not in action:
                issues.append(f"{race}的禁忌行为: {taboo}--需要特殊理由")
        return issues

    def to_prompt(self) -> str:
        lines = ["【魔法体系状态】"]
        for name, cp in self._character_power.items():
            level_name = MAGIC_LEVELS[cp["level"] - 1] if cp["level"] <= len(MAGIC_LEVELS) else "未知"
            aff = f" 亲和: {', '.join(cp['affinities'])}" if cp["affinities"] else ""
            lines.append(f"  {name}: {level_name}(Lv{cp['level']}) 魔力:{cp['mana_current']}/{cp['mana_max']}{aff}")
        return "\n".join(lines) if len(lines) > 1 else ""
