"""
Technology Tree — validates technology consistency for sci-fi novels.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


CIVILIZATION_TIERS = {
    0: "前工业文明(无电子技术)",
    1: "信息时代(当前人类水平)",
    2: "星际文明(掌握恒星际航行)",
    3: "银河文明(能量操控/亚光速)",
    4: "超光速文明(曲速/虫洞)",
    5: "神级文明(物理法则操控)",
}


@dataclass
class Technology:
    name: str
    tier_required: int
    description: str = ""
    prerequisites: List[str] = field(default_factory=list)
    energy_cost: str = "medium"
    side_effects: List[str] = field(default_factory=list)
    forbidden: bool = False


class TechnologyTree:
    """Validates technology progression and consistency in sci-fi writing."""

    def __init__(self, civilization_tier: int = 1):
        self.civilization_tier = civilization_tier
        self._technologies: Dict[str, Technology] = {}
        self._known_techs: set = set()

    def set_tier(self, tier: int) -> None:
        self.civilization_tier = max(0, min(5, tier))

    def unlock_tech(self, tech_name: str) -> None:
        self._known_techs.add(tech_name)

    def can_use(self, tech_name: str) -> tuple:
        issues = []
        tech = self._technologies.get(tech_name)
        if not tech:
            return True, []
        if tech.forbidden:
            issues.append(f"{tech_name} 已被标记为禁忌技术")
        if self.civilization_tier < tech.tier_required:
            tier_name = CIVILIZATION_TIERS.get(tech.tier_required, f"T{tech.tier_required}")
            issues.append(f"{tech_name} 需要{tier_name}，当前: {CIVILIZATION_TIERS.get(self.civilization_tier)}")
        for prereq in tech.prerequisites:
            if prereq not in self._known_techs:
                issues.append(f"{tech_name} 依赖前置技术: {prereq}")
        return len(issues) == 0, issues

    def check_tier_jump(self, tech_name: str, current_tier: int) -> List[str]:
        issues = []
        tech = self._technologies.get(tech_name)
        if not tech:
            return issues
        gap = tech.tier_required - current_tier
        if gap > 2:
            issues.append(f"{tech_name} 跨越了{gap}个文明等级--需要中间技术作为铺垫")
        return issues

    def add_technology(self, tech: Technology) -> None:
        self._technologies[tech.name] = tech

    def check_alien_logic(self, alien_species: str, action: str) -> List[str]:
        alien_traits = {
            "蜂巢意识": {"logic": "个体行为必须服务于集体利益", "taboos": ["自私行为", "个体主义"]},
            "硅基生命": {"logic": "思维基于计算而非情感", "taboos": ["冲动决策", "利他主义"]},
            "能量生命": {"logic": "无物理束缚，重视信息/能量交换", "taboos": ["物质执着", "肉体欲望"]},
        }
        for species_key, traits in alien_traits.items():
            if species_key in alien_species:
                issues = []
                for taboo in traits["taboos"]:
                    if taboo in action:
                        issues.append(f"{species_key}的禁忌行为: {taboo}--需解释")
                return issues
        return []

    def to_prompt(self) -> str:
        tier_name = CIVILIZATION_TIERS.get(self.civilization_tier, f"T{self.civilization_tier}")
        lines = [f"【科技体系状态】文明等级: {tier_name}"]
        if self._known_techs:
            lines.append(f"  已知技术: {', '.join(sorted(self._known_techs)[:10])}")
        return "\n".join(lines)
