"""
World Agent - 世界规则引擎
检查行为是否符合世界观约束，维护世界一致性
"""

from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from enum import Enum
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("world.world_agent")



class ConstraintType(Enum):
    """约束类型"""
    POWER_SYSTEM = "power_system"      # 力量体系约束
    FACTION = "faction"                # 阵营约束
    TABOO = "taboo"                    # 禁忌约束
    GEOGRAPHY = "geography"            # 地理约束
    RESOURCE = "resource"              # 资源约束
    CUSTOM = "custom"                  # 自定义约束


@dataclass
class WorldRule:
    """世界规则"""
    id: str
    name: str
    description: str
    rule_type: str                    # ConstraintType
    conditions: Dict[str, Any] = field(default_factory=dict)  # 触发条件
    effects: Dict[str, Any] = field(default_factory=dict)     # 违反后果
    severity: int = 1                 # 严重程度 1-5

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "rule_type": self.rule_type,
            "conditions": self.conditions,
            "effects": self.effects,
            "severity": self.severity,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorldRule":
        return cls(
            id=data.get("id", ""),
            name=data.get("name", ""),
            description=data.get("description", ""),
            rule_type=data.get("rule_type", ConstraintType.CUSTOM.value),
            conditions=data.get("conditions", {}),
            effects=data.get("effects", {}),
            severity=data.get("severity", 1),
        )


@dataclass
class PowerLevel:
    """力量等级定义"""
    name: str
    min_value: int
    max_value: int
    abilities: List[str] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)


@dataclass
class Faction:
    """阵营定义"""
    id: str
    name: str
    power: int                          # 势力强度 1-100
    description: str = ""
    leader: str = ""
    territory: List[str] = field(default_factory=list)
    allies: List[str] = field(default_factory=list)
    enemies: List[str] = field(default_factory=list)
    resources: List[str] = field(default_factory=list)


@dataclass
class WorldConstraint:
    """世界约束检查结果"""
    allowed: bool
    rule_id: str = ""
    rule_name: str = ""
    message: str = ""
    suggestions: List[str] = field(default_factory=list)


class WorldAgent:
    """
    世界规则引擎 Agent

    职责：
    1. 检查行为是否符合世界观
    2. 维护力量体系一致性
    3. 管理阵营关系
    4. 检查地理/资源约束
    """

    def __init__(self, worldview_data: Optional[Dict[str, Any]] = None):
        self.rules: Dict[str, WorldRule] = {}
        self.power_levels: List[PowerLevel] = []
        self.factions: Dict[str, Faction] = {}
        self.taboos: List[str] = []
        self.consensus: List[str] = []

        if worldview_data:
            self.load_worldview(worldview_data)

    def load_worldview(self, data: Dict[str, Any]) -> None:
        """加载世界观数据"""
        # 加载力量体系
        power_system = data.get("power_system", {})
        if power_system:
            levels = power_system.get("levels", [])
            for i, level_name in enumerate(levels):
                self.power_levels.append(PowerLevel(
                    name=level_name,
                    min_value=i * 20,
                    max_value=(i + 1) * 20 - 1,
                ))

        # 加载阵营
        factions_data = data.get("factions", [])
        for f in factions_data:
            faction = Faction(
                id=f.get("id", f.get("name", "")),
                name=f.get("name", ""),
                power=f.get("power", 50),
                description=f.get("description", ""),
                leader=f.get("leader", ""),
                territory=f.get("territory", []),
                allies=f.get("allies", []),
                enemies=f.get("enemies", []),
                resources=f.get("resources", []),
            )
            self.factions[faction.id] = faction

        # 加载禁忌
        self.taboos = data.get("taboos", [])

        # 加载共识
        self.consensus = data.get("consensus", [])

        # 从世界观生成规则
        self._generate_rules_from_worldview(data)

        _logger.info(f"Loaded worldview: {len(self.rules)} rules, {len(self.factions)} factions")

    def _generate_rules_from_worldview(self, data: Dict[str, Any]) -> None:
        """从世界观数据生成规则"""
        # 力量体系规则
        power_system = data.get("power_system", {})
        if power_system:
            limit = power_system.get("limit", "")
            if limit:
                rule = WorldRule(
                    id="power_system_limit",
                    name="力量体系限制",
                    description=limit,
                    rule_type=ConstraintType.POWER_SYSTEM.value,
                    severity=3,
                )
                self.rules[rule.id] = rule

        # 禁忌规则
        for i, taboo in enumerate(self.taboos):
            rule = WorldRule(
                id=f"taboo_{i}",
                name=f"禁忌：{taboo}",
                description=f"违反此禁忌将导致严重后果",
                rule_type=ConstraintType.TABOO.value,
                severity=5,
            )
            self.rules[rule.id] = rule

    def check_action(
        self,
        action: str,
        character_name: str,
        character_power: int,
        context: Dict[str, Any],
    ) -> WorldConstraint:
        """
        检查行为是否符合世界规则

        Args:
            action: 行为描述
            character_name: 角色名
            character_power: 角色实力
            context: 上下文信息

        Returns:
            WorldConstraint 检查结果
        """
        # 1. 检查禁忌
        for taboo in self.taboos:
            if taboo in action:
                return WorldConstraint(
                    allowed=False,
                    rule_name=f"禁忌：{taboo}",
                    message=f"此行为违反世界禁忌「{taboo}」",
                    suggestions=[f"修改行为以避免触犯「{taboo}」"],
                )

        # 2. 检查力量体系
        power_check = self._check_power_constraint(action, character_power, context)
        if not power_check.allowed:
            return power_check

        # 3. 检查阵营约束
        faction_check = self._check_faction_constraint(action, character_name, context)
        if not faction_check.allowed:
            return faction_check

        # 4. 检查自定义规则
        for rule_id, rule in self.rules.items():
            if self._rule_applies(rule, action, context):
                if not self._check_rule(rule, action, context):
                    return WorldConstraint(
                        allowed=False,
                        rule_id=rule.id,
                        rule_name=rule.name,
                        message=f"违反规则：{rule.description}",
                        suggestions=self._get_suggestions(rule, action),
                    )

        return WorldConstraint(allowed=True)

    def _check_power_constraint(
        self,
        action: str,
        character_power: int,
        context: Dict[str, Any],
    ) -> WorldConstraint:
        """检查力量体系约束"""
        # 检查是否有越级行为
        target_power = context.get("target_power", 0)

        # 如果对手实力远超自己（差距 > 30），需要特殊条件
        if target_power > 0 and target_power - character_power > 30:
            # 检查是否有特殊道具/帮助
            has_special_item = context.get("special_item", False)
            has_ally_help = context.get("ally_help", False)

            if not (has_special_item or has_ally_help):
                return WorldConstraint(
                    allowed=False,
                    rule_name="力量差距过大",
                    message=f"角色实力({character_power})与目标({target_power})差距过大，无法直接对抗",
                    suggestions=[
                        "寻找强力道具或盟友帮助",
                        "使用智谋而非武力",
                        "先提升自身实力",
                    ],
                )

        return WorldConstraint(allowed=True)

    def _check_faction_constraint(
        self,
        action: str,
        character_name: str,
        context: Dict[str, Any],
    ) -> WorldConstraint:
        """检查阵营约束"""
        character_faction = context.get("character_faction", "")
        target_faction = context.get("target_faction", "")

        if not character_faction or not target_faction:
            return WorldConstraint(allowed=True)

        # 检查是否攻击盟友
        char_faction = self.factions.get(character_faction)
        if char_faction and target_faction in char_faction.allies:
            return WorldConstraint(
                allowed=False,
                rule_name="阵营约束",
                message=f"{character_faction}与{target_faction}是盟友，不应直接冲突",
                suggestions=[
                    "通过外交途径解决",
                    "寻找第三方介入",
                    "暗中行动避免暴露",
                ],
            )

        return WorldConstraint(allowed=True)

    def _rule_applies(self, rule: WorldRule, action: str, context: Dict[str, Any]) -> bool:
        """检查规则是否适用于当前行为"""
        conditions = rule.conditions
        if not conditions:
            return True  # 无条件规则始终适用

        # 检查关键词
        keywords = conditions.get("keywords", [])
        if keywords:
            for keyword in keywords:
                if keyword in action:
                    return True
            return False

        return True

    def _check_rule(self, rule: WorldRule, action: str, context: Dict[str, Any]) -> bool:
        """检查行为是否符合规则"""
        # 检查禁忌类规则：行为是否触犯禁忌关键词
        if rule.rule_type == ConstraintType.TABOO.value:
            taboo_keywords = rule.conditions.get("keywords", [])
            if taboo_keywords:
                action_lower = action.lower()
                for keyword in taboo_keywords:
                    if keyword.lower() in action_lower:
                        _logger.info(f"TABOO violation: '{action}' matches taboo '{keyword}' (rule: {rule.name})")
                        return False
            # 如果没有关键词配置，检查行为是否与规则描述冲突
            if rule.description and rule.description in action:
                _logger.info(f"TABOO violation: action matches rule description '{rule.name}'")
                return False

        # 检查力量体系规则：行为是否超出角色能力范围
        if rule.rule_type == ConstraintType.POWER_SYSTEM.value:
            char_power = context.get("character_power", 0)
            required_power = rule.conditions.get("min_power", 0)
            if required_power > 0 and char_power < required_power:
                _logger.info(f"POWER violation: character power {char_power} < required {required_power}")
                return False
            # 检查是否使用了超出当前等级的能力
            forbidden_abilities = rule.conditions.get("forbidden_abilities", [])
            if forbidden_abilities:
                action_lower = action.lower()
                for ability in forbidden_abilities:
                    if ability.lower() in action_lower:
                        _logger.info(f"POWER violation: '{action}' uses forbidden ability '{ability}'")
                        return False

        # 检查阵营规则：行为是否违反阵营关系
        if rule.rule_type == ConstraintType.FACTION.value:
            char_faction = context.get("character_faction", "")
            enemy_factions = rule.conditions.get("enemy_factions", [])
            if char_faction and char_faction in enemy_factions:
                # 检查行为是否涉及敌对阵营的合作
                ally_actions = rule.conditions.get("ally_keywords", [])
                if ally_actions:
                    action_lower = action.lower()
                    for keyword in ally_actions:
                        if keyword.lower() in action_lower:
                            _logger.info(f"FACTION violation: '{action}' involves enemy faction")
                            return False

        # 地理约束检查
        if rule.rule_type == ConstraintType.GEOGRAPHY.value:
            current_location = context.get("location", "")
            forbidden_locations = rule.conditions.get("forbidden_locations", [])
            if current_location and current_location in forbidden_locations:
                allowed_actions = rule.conditions.get("allowed_actions", [])
                if allowed_actions:
                    action_lower = action.lower()
                    if not any(a.lower() in action_lower for a in allowed_actions):
                        _logger.info(f"GEOGRAPHY violation: '{action}' not allowed in '{current_location}'")
                        return False

        # 默认通过（无法判断时不过度限制）
        return True

    def _get_suggestions(self, rule: WorldRule, action: str) -> List[str]:
        """获取修改建议"""
        suggestions = []

        if rule.rule_type == ConstraintType.POWER_SYSTEM.value:
            suggestions.append("提升实力后再尝试")
            suggestions.append("寻找替代方案")
        elif rule.rule_type == ConstraintType.TABOO.value:
            suggestions.append("避免触犯禁忌")
            suggestions.append("寻找绕过禁忌的方法")
        elif rule.rule_type == ConstraintType.FACTION.value:
            suggestions.append("考虑阵营关系")
            suggestions.append("通过外交途径")

        return suggestions

    def get_available_actions(
        self,
        character_name: str,
        character_power: int,
        character_faction: str = "",
        location: str = "",
    ) -> List[Dict[str, Any]]:
        """
        获取角色可用的行动选项（基于世界观）

        Returns:
            可用行动列表，每个行动包含 name, description, requirements
        """
        actions = []

        # 基础行动
        actions.append({
            "name": "探索",
            "description": "探索当前区域，发现新事物",
            "requirements": {},
        })

        actions.append({
            "name": "休息",
            "description": "休息恢复体力",
            "requirements": {},
        })

        # 基于实力的行动
        if character_power >= 30:
            actions.append({
                "name": "战斗",
                "description": "与敌人战斗",
                "requirements": {"min_power": 30},
            })

        if character_power >= 50:
            actions.append({
                "name": "修炼",
                "description": "进行修炼提升实力",
                "requirements": {"min_power": 50},
            })

        # 基于阵营的行动
        if character_faction:
            faction = self.factions.get(character_faction)
            if faction:
                actions.append({
                    "name": "阵营任务",
                    "description": f"执行{faction.name}的任务",
                    "requirements": {"faction": character_faction},
                })

                # 基于阵营敌人的行动
                for enemy_id in faction.enemies:
                    enemy = self.factions.get(enemy_id)
                    if enemy:
                        actions.append({
                            "name": f"对抗{enemy.name}",
                            "description": f"与敌对阵营{enemy.name}对抗",
                            "requirements": {"faction": character_faction, "target_faction": enemy_id},
                        })

        return actions

    def get_world_context(self) -> str:
        """获取世界观数据的文本描述（用于提示词）"""
        lines = []

        if self.power_levels:
            lines.append("【力量体系】")
            for level in self.power_levels:
                lines.append(f"  - {level.name}: 实力 {level.min_value}-{level.max_value}")

        if self.factions:
            lines.append("\n【阵营势力】")
            for faction in self.factions.values():
                lines.append(f"  - {faction.name}: 势力强度 {faction.power}")
                if faction.leader:
                    lines.append(f"    首领: {faction.leader}")
                if faction.enemies:
                    lines.append(f"    敌对: {', '.join(faction.enemies)}")

        if self.taboos:
            lines.append("\n【世界禁忌】")
            for taboo in self.taboos:
                lines.append(f"  - {taboo}")

        if self.consensus:
            lines.append("\n【社会共识】")
            for consensus in self.consensus:
                lines.append(f"  - {consensus}")

        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        """序列化"""
        return {
            "rules": {k: v.to_dict() for k, v in self.rules.items()},
            "power_levels": [{"name": l.name, "min": l.min_value, "max": l.max_value} for l in self.power_levels],
            "factions": {k: {"id": v.id, "name": v.name, "power": v.power} for k, v in self.factions.items()},
            "taboos": self.taboos,
            "consensus": self.consensus,
        }
