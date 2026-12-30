"""
AI Novel Agent - 世界观系统
支持结构化世界观设定、Prompt 注入和自动生成
"""

import json
import re
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("world.worldview")



# ==================== 世界观数据结构 ====================

@dataclass
class WorldRules:
    """世界规则"""
    physics: str = ""           # 物理规则（如"弱物理 + 强灵气"）
    magic: str = ""             # 魔法/超自然规则
    death: str = "不可复活"      # 死亡规则
    time_flow: str = "正常"      # 时间流速


@dataclass
class PowerLevel:
    """力量等级"""
    name: str = ""              # 等级名称
    description: str = ""       # 等级描述
    requirements: str = ""      # 晋升条件


@dataclass
class PowerSystem:
    """力量体系"""
    levels: List[str] = field(default_factory=list)           # 等级列表
    upgrade_method: str = ""                                   # 晋升方法
    limit: str = ""                                            # 体系限制
    level_details: List[Dict[str, str]] = field(default_factory=list)  # 详细等级信息


@dataclass
class Faction:
    """势力/阵营"""
    name: str = ""              # 势力名称
    type: str = ""              # 势力类型（宗门、帝国、组织等）
    power: int = 50             # 势力强度 1-100
    description: str = ""       # 势力描述
    leader: str = ""            # 领导者
    territory: str = ""         # 领地
    allies: List[str] = field(default_factory=list)    # 盟友
    enemies: List[str] = field(default_factory=list)   # 敌对


@dataclass
class Resource:
    """资源"""
    name: str = ""              # 资源名称
    type: str = ""              # 资源类型
    rarity: str = "普通"         # 稀有度
    description: str = ""       # 描述
    usage: str = ""             # 用途


@dataclass
class Conflict:
    """冲突"""
    name: str = ""              # 冲突名称
    type: str = ""              # 冲突类型
    parties: List[str] = field(default_factory=list)   # 冲突方
    description: str = ""       # 描述
    impact: str = ""            # 影响


@dataclass
class Geography:
    """地理设定"""
    name: str = ""              # 地区名称
    type: str = ""              # 地区类型（大陆、海域、秘境等）
    description: str = ""       # 描述
    resources: List[str] = field(default_factory=list)  # 特产资源
    dangers: List[str] = field(default_factory=list)    # 危险


@dataclass
class Worldview:
    """完整世界观定义"""
    id: str = ""
    work_id: str = ""
    name: str = ""              # 世界名称
    type: str = ""              # 世界类型（修仙世界、现代都市、科幻星际等）

    # 核心规则
    rules: Dict[str, str] = field(default_factory=dict)

    # 力量体系
    power_system: Dict[str, Any] = field(default_factory=dict)

    # 势力阵营
    factions: List[Dict[str, Any]] = field(default_factory=list)

    # 资源
    resources: List[str] = field(default_factory=list)
    resource_details: List[Dict[str, str]] = field(default_factory=list)

    # 冲突
    conflicts: List[str] = field(default_factory=list)
    conflict_details: List[Dict[str, Any]] = field(default_factory=list)

    # 地理
    geography: List[Dict[str, Any]] = field(default_factory=list)

    # 历史背景
    history: str = ""

    # 禁忌与共识
    taboos: List[str] = field(default_factory=list)
    consensus: List[str] = field(default_factory=list)

    # 扩展字段
    extra: Dict[str, Any] = field(default_factory=dict)

    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return {
            "id": self.id,
            "work_id": self.work_id,
            "name": self.name,
            "type": self.type,
            "rules": self.rules,
            "power_system": self.power_system,
            "factions": self.factions,
            "resources": self.resources,
            "resource_details": self.resource_details,
            "conflicts": self.conflicts,
            "conflict_details": self.conflict_details,
            "geography": self.geography,
            "history": self.history,
            "taboos": self.taboos,
            "consensus": self.consensus,
            "extra": self.extra,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Worldview":
        """从字典创建"""
        return cls(
            id=data.get("id", ""),
            work_id=data.get("work_id", ""),
            name=data.get("name", ""),
            type=data.get("type", ""),
            rules=data.get("rules", {}),
            power_system=data.get("power_system", {}),
            factions=data.get("factions", []),
            resources=data.get("resources", []),
            resource_details=data.get("resource_details", []),
            conflicts=data.get("conflicts", []),
            conflict_details=data.get("conflict_details", []),
            geography=data.get("geography", []),
            history=data.get("history", ""),
            taboos=data.get("taboos", []),
            consensus=data.get("consensus", []),
            extra=data.get("extra", {}),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
        )


# ==================== 世界观 Prompt 构建器 ====================

class WorldviewPromptBuilder:
    """
    构建世界观 Prompt 注入内容
    """

    @staticmethod
    def build_rules_prompt(worldview: Worldview) -> str:
        """构建世界规则 Prompt"""
        rules = worldview.rules
        if not rules:
            return ""

        lines = ["【世界规则】"]
        if rules.get("physics"):
            lines.append(f"物理法则：{rules['physics']}")
        if rules.get("magic"):
            lines.append(f"超自然体系：{rules['magic']}")
        if rules.get("death"):
            lines.append(f"死亡规则：{rules['death']}")
        if rules.get("time_flow"):
            lines.append(f"时间流速：{rules['time_flow']}")

        return "\n".join(lines)

    @staticmethod
    def build_power_system_prompt(worldview: Worldview) -> str:
        """构建力量体系 Prompt"""
        ps = worldview.power_system
        if not ps:
            return ""

        lines = ["【力量体系】"]

        levels = ps.get("levels", [])
        if levels:
            lines.append(f"等级体系：{' → '.join(levels)}")

        if ps.get("upgrade_method"):
            lines.append(f"晋升方法：{ps['upgrade_method']}")

        if ps.get("limit"):
            lines.append(f"体系限制：{ps['limit']}")

        # 详细等级信息
        level_details = ps.get("level_details", [])
        if level_details:
            lines.append("\n等级详情：")
            for detail in level_details:
                name = detail.get("name", "")
                desc = detail.get("description", "")
                req = detail.get("requirements", "")
                if name:
                    line = f"  {name}"
                    if desc:
                        line += f"：{desc}"
                    if req:
                        line += f"（晋升条件：{req}）"
                    lines.append(line)

        return "\n".join(lines)

    @staticmethod
    def build_factions_prompt(worldview: Worldview) -> str:
        """构建势力阵营 Prompt"""
        factions = worldview.factions
        if not factions:
            return ""

        lines = ["【势力阵营】"]

        for faction in factions:
            name = faction.get("name", "")
            if not name:
                continue

            ftype = faction.get("type", "")
            power = faction.get("power", 50)
            desc = faction.get("description", "")

            line = f"【{name}】"
            if ftype:
                line += f"（{ftype}）"
            line += f" - 实力：{power}/100"
            if desc:
                line += f"\n  {desc}"

            leader = faction.get("leader", "")
            if leader:
                line += f"\n  领导者：{leader}"

            territory = faction.get("territory", "")
            if territory:
                line += f"\n  领地：{territory}"

            allies = faction.get("allies", [])
            if allies:
                line += f"\n  盟友：{', '.join(allies)}"

            enemies = faction.get("enemies", [])
            if enemies:
                line += f"\n  敌对：{', '.join(enemies)}"

            lines.append(line)

        return "\n".join(lines)

    @staticmethod
    def build_resources_prompt(worldview: Worldview) -> str:
        """构建资源 Prompt"""
        resources = worldview.resources
        resource_details = worldview.resource_details

        if not resources and not resource_details:
            return ""

        lines = ["【重要资源】"]

        if resources:
            lines.append(f"核心资源：{', '.join(resources)}")

        if resource_details:
            lines.append("\n资源详情：")
            for r in resource_details:
                name = r.get("name", "")
                if not name:
                    continue
                rarity = r.get("rarity", "普通")
                usage = r.get("usage", "")
                line = f"  {name}（{rarity}）"
                if usage:
                    line += f" - {usage}"
                lines.append(line)

        return "\n".join(lines)

    @staticmethod
    def build_conflicts_prompt(worldview: Worldview) -> str:
        """构建冲突 Prompt"""
        conflicts = worldview.conflicts
        conflict_details = worldview.conflict_details

        if not conflicts and not conflict_details:
            return ""

        lines = ["【核心冲突】"]

        if conflicts:
            lines.append(f"主要矛盾：{', '.join(conflicts)}")

        if conflict_details:
            lines.append("\n冲突详情：")
            for c in conflict_details:
                name = c.get("name", "")
                if not name:
                    continue
                ctype = c.get("type", "")
                parties = c.get("parties", [])
                impact = c.get("impact", "")

                line = f"  {name}"
                if ctype:
                    line += f"（{ctype}）"
                if parties:
                    line += f" - 涉及：{', '.join(parties)}"
                if impact:
                    line += f"\n    影响：{impact}"
                lines.append(line)

        return "\n".join(lines)

    @staticmethod
    def build_geography_prompt(worldview: Worldview) -> str:
        """构建地理 Prompt"""
        geography = worldview.geography
        if not geography:
            return ""

        lines = ["【世界地理】"]

        for g in geography:
            name = g.get("name", "")
            if not name:
                continue

            gtype = g.get("type", "")
            desc = g.get("description", "")

            line = f"【{name}】"
            if gtype:
                line += f"（{gtype}）"
            if desc:
                line += f" - {desc}"

            resources = g.get("resources", [])
            if resources:
                line += f"\n  特产：{', '.join(resources)}"

            dangers = g.get("dangers", [])
            if dangers:
                line += f"\n  危险：{', '.join(dangers)}"

            lines.append(line)

        return "\n".join(lines)

    @staticmethod
    def build_taboos_prompt(worldview: Worldview) -> str:
        """构建禁忌与共识 Prompt"""
        taboos = worldview.taboos
        consensus = worldview.consensus

        if not taboos and not consensus:
            return ""

        lines = []

        if taboos:
            lines.append("【世界禁忌】")
            for t in taboos:
                lines.append(f"  - {t}")

        if consensus:
            if lines:
                lines.append("")
            lines.append("【社会共识】")
            for c in consensus:
                lines.append(f"  - {c}")

        return "\n".join(lines)

    @staticmethod
    def build_full_prompt(
        worldview: Worldview,
        include_rules: bool = True,
        include_power: bool = True,
        include_factions: bool = True,
        include_resources: bool = True,
        include_conflicts: bool = True,
        include_geography: bool = False,
        include_taboos: bool = True,
    ) -> str:
        """构建完整世界观 Prompt"""
        sections = []

        # 世界名称和类型
        if worldview.name:
            header = f"【世界观：{worldview.name}】"
            if worldview.type:
                header += f"（{worldview.type}）"
            sections.append(header)

        if include_rules:
            rules_prompt = WorldviewPromptBuilder.build_rules_prompt(worldview)
            if rules_prompt:
                sections.append(rules_prompt)

        if include_power:
            power_prompt = WorldviewPromptBuilder.build_power_system_prompt(worldview)
            if power_prompt:
                sections.append(power_prompt)

        if include_factions:
            factions_prompt = WorldviewPromptBuilder.build_factions_prompt(worldview)
            if factions_prompt:
                sections.append(factions_prompt)

        if include_resources:
            resources_prompt = WorldviewPromptBuilder.build_resources_prompt(worldview)
            if resources_prompt:
                sections.append(resources_prompt)

        if include_conflicts:
            conflicts_prompt = WorldviewPromptBuilder.build_conflicts_prompt(worldview)
            if conflicts_prompt:
                sections.append(conflicts_prompt)

        if include_geography:
            geography_prompt = WorldviewPromptBuilder.build_geography_prompt(worldview)
            if geography_prompt:
                sections.append(geography_prompt)

        if include_taboos:
            taboos_prompt = WorldviewPromptBuilder.build_taboos_prompt(worldview)
            if taboos:
                sections.append(taboos_prompt)

        # 历史背景
        if worldview.history:
            sections.append(f"【历史背景】\n{worldview.history}")

        return "\n\n".join(sections)


# ==================== 世界观管理器 ====================

class WorldviewManager:
    """
    世界观管理器
    管理作品的世界观设定
    """

    def __init__(self, work_id: str):
        self.work_id = work_id
        self.worldview: Optional[Worldview] = None

    def create_worldview(
        self,
        name: str,
        world_type: str = "",
        **kwargs
    ) -> Worldview:
        """创建世界观"""
        now = datetime.now().isoformat()

        self.worldview = Worldview(
            id=f"world_{uuid.uuid4().hex[:8]}",
            work_id=self.work_id,
            name=name,
            type=world_type,
            rules=kwargs.get("rules", {}),
            power_system=kwargs.get("power_system", {}),
            factions=kwargs.get("factions", []),
            resources=kwargs.get("resources", []),
            resource_details=kwargs.get("resource_details", []),
            conflicts=kwargs.get("conflicts", []),
            conflict_details=kwargs.get("conflict_details", []),
            geography=kwargs.get("geography", []),
            history=kwargs.get("history", ""),
            taboos=kwargs.get("taboos", []),
            consensus=kwargs.get("consensus", []),
            extra=kwargs.get("extra", {}),
            created_at=now,
            updated_at=now,
        )

        return self.worldview

    def get_worldview(self) -> Optional[Worldview]:
        """获取世界观"""
        return self.worldview

    def update_worldview(self, worldview: Worldview) -> None:
        """更新世界观"""
        worldview.updated_at = datetime.now().isoformat()
        self.worldview = worldview

    def add_faction(self, faction: Dict[str, Any]) -> None:
        """添加势力"""
        if not self.worldview:
            return
        self.worldview.factions.append(faction)
        self.worldview.updated_at = datetime.now().isoformat()

    def add_resource(self, resource: str, detail: Optional[Dict[str, str]] = None) -> None:
        """添加资源"""
        if not self.worldview:
            return
        if resource not in self.worldview.resources:
            self.worldview.resources.append(resource)
        if detail:
            self.worldview.resource_details.append(detail)
        self.worldview.updated_at = datetime.now().isoformat()

    def add_conflict(self, conflict: str, detail: Optional[Dict[str, Any]] = None) -> None:
        """添加冲突"""
        if not self.worldview:
            return
        if conflict not in self.worldview.conflicts:
            self.worldview.conflicts.append(conflict)
        if detail:
            self.worldview.conflict_details.append(detail)
        self.worldview.updated_at = datetime.now().isoformat()

    def add_geography(self, geography: Dict[str, Any]) -> None:
        """添加地理设定"""
        if not self.worldview:
            return
        self.worldview.geography.append(geography)
        self.worldview.updated_at = datetime.now().isoformat()

    def to_dict(self) -> Dict[str, Any]:
        """序列化为字典"""
        if not self.worldview:
            return {}
        return self.worldview.to_dict()

    def from_dict(self, data: Dict[str, Any]) -> None:
        """从字典反序列化"""
        if data:
            self.worldview = Worldview.from_dict(data)


# ==================== 世界观 JSON 解析器 ====================

def parse_worldview_json(json_str: str, work_id: str = "") -> Optional[Worldview]:
    """
    解析 JSON 格式的世界观数据

    支持格式：
    {
      "name": "玄天界",
      "type": "修仙世界",
      "rules": {...},
      "power_system": {...},
      "factions": [...],
      "resources": [...],
      "conflicts": [...]
    }
    """
    try:
        # 尝试提取 JSON
        json_match = re.search(r'```json\s*([\s\S]*?)\s*```', json_str)
        if json_match:
            json_str = json_match.group(1)

        data = json.loads(json_str)

        now = datetime.now().isoformat()
        worldview = Worldview(
            id=f"world_{uuid.uuid4().hex[:8]}",
            work_id=work_id,
            name=data.get("name", ""),
            type=data.get("type", ""),
            rules=data.get("rules", {}),
            power_system=data.get("power_system", {}),
            factions=data.get("factions", []),
            resources=data.get("resources", []),
            resource_details=data.get("resource_details", []),
            conflicts=data.get("conflicts", []),
            conflict_details=data.get("conflict_details", []),
            geography=data.get("geography", []),
            history=data.get("history", ""),
            taboos=data.get("taboos", []),
            consensus=data.get("consensus", []),
            extra=data.get("extra", {}),
            created_at=now,
            updated_at=now,
        )

        return worldview

    except (json.JSONDecodeError, Exception) as e:
        _logger.error(f"Failed to parse JSON: {e}")
        return None


def format_worldview_text(worldview: Worldview) -> str:
    """将世界观格式化为可读文本"""

    return WorldviewPromptBuilder.build_full_prompt(worldview)
