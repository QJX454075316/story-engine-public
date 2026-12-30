"""
AI Novel Agent - 角色系统
支持静态设定、动态状态、关系网络、记忆片段和 Prompt 注入
"""

import os
import json
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict
from datetime import datetime


# ==================== 情绪系统 ====================

# 预设情绪标签
EMOTION_LABELS = [
    "平静", "快乐", "悲伤", "愤怒", "恐惧",
    "焦虑", "惊喜", "厌恶", "期待", "困惑",
    "羞愧", "骄傲", "嫉妒", "感激", "释然",
    "绝望", "希望", "爱慕", "仇恨", "同情",
]


# ==================== 性格系统 ====================

# 小说常用性格维度（权重 -5 到 +5）
PERSONALITY_DIMENSIONS = {
    # 正向特质
    "勇敢": "面对危险和困难时的勇气程度",
    "智慧": "思考深度、决策能力、知识储备",
    "善良": "对他人友善、乐于助人的程度",
    "忠诚": "对朋友、信念的坚守程度",
    "坚韧": "面对挫折的承受力和恢复力",
    "正直": "坚持正义、诚实守信的程度",
    "乐观": "积极向上的心态程度",
    "自信": "对自身能力的确信程度",
    "果断": "决策时的果敢程度",
    "宽容": "原谅他人过错的胸怀",

    # 负向特质（正向表达，负值表示）
    "狡诈": "心机深沉、善于算计的程度",
    "冷酷": "对他人冷漠无情的程度",
    "傲慢": "自高自大、轻视他人的程度",
    "贪婪": "对权力、财富的过度追求",
    "嫉妒": "见不得他人好的程度",
    "偏执": "固执己见、难以变通的程度",
    "冲动": "行事鲁莽、不计后果的程度",
    "懦弱": "面对困难退缩的程度",
    "自私": "只顾自身利益的程度",
    "多疑": "不轻易信任他人的程度",
}

# 性格维度分类
PERSONALITY_CATEGORIES = {
    "正向特质": ["勇敢", "智慧", "善良", "忠诚", "坚韧", "正直", "乐观", "自信", "果断", "宽容"],
    "负向特质": ["狡诈", "冷酷", "傲慢", "贪婪", "嫉妒", "偏执", "冲动", "懦弱", "自私", "多疑"],
}


@dataclass
class PersonalityTrait:
    """
    单个性格特质
    """
    dimension: str = ""       # 维度名称
    value: int = 0            # 权重值 -5 到 +5
    description: str = ""     # 具体表现描述

    def __post_init__(self):
        if self.value < -5:
            self.value = -5
        elif self.value > 5:
            self.value = 5


@dataclass
class PersonalityProfile:
    """
    性格画像（多维度权重）
    """
    traits: Dict[str, int] = field(default_factory=dict)  # dimension -> value (-5 to +5)
    descriptions: Dict[str, str] = field(default_factory=dict)  # dimension -> description

    def set_trait(self, dimension: str, value: int, description: str = "") -> None:
        """设置性格特质"""
        value = max(-5, min(5, value))
        self.traits[dimension] = value
        if description:
            self.descriptions[dimension] = description

    def get_trait(self, dimension: str) -> int:
        """获取性格特质值"""
        return self.traits.get(dimension, 0)

    def get_description(self, dimension: str) -> str:
        """获取性格特质描述"""
        return self.descriptions.get(dimension, "")

    def get_top_traits(self, n: int = 5, positive: bool = True) -> List[Dict[str, Any]]:
        """获取最显著的特质"""
        items = [(k, v) for k, v in self.traits.items() if v != 0]
        if positive:
            items = [(k, v) for k, v in items if v > 0]
            items.sort(key=lambda x: -x[1])
        else:
            items = [(k, v) for k, v in items if v < 0]
            items.sort(key=lambda x: x[1])

        return [{"dimension": k, "value": v, "description": self.descriptions.get(k, "")}
                for k, v in items[:n]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "traits": self.traits,
            "descriptions": self.descriptions,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PersonalityProfile":
        return cls(
            traits=data.get("traits", {}),
            descriptions=data.get("descriptions", {}),
        )

    def get_summary(self) -> str:
        """获取性格摘要文本"""
        if not self.traits:
            return ""

        lines = []
        for dim, value in sorted(self.traits.items(), key=lambda x: -abs(x[1])):
            if value == 0:
                continue
            desc = self.descriptions.get(dim, "")
            if desc:
                lines.append(f"{dim}({value:+d}): {desc}")
            else:
                lines.append(f"{dim}({value:+d})")

        return "、".join(lines)


@dataclass
class EmotionalState:
    """
    情绪状态（单维强度模型）
    """
    label: str = ""           # 情绪标签（如"愤怒"、"平静"）
    intensity: int = 5        # 强度 1-10
    reason: str = ""          # 情绪原因
    chapter_id: str = ""      # 关联章节
    timestamp: str = ""       # 记录时间

    def __post_init__(self):
        # 确保 intensity 在有效范围内
        if self.intensity < 1:
            self.intensity = 1
        elif self.intensity > 10:
            self.intensity = 10


@dataclass
class EmotionalHistory:
    """
    情绪历史记录
    """
    entries: List[Dict[str, Any]] = field(default_factory=list)  # 使用字典列表便于序列化

    def add(self, state: EmotionalState) -> None:
        """添加情绪记录"""
        entry = {
            "label": state.label,
            "intensity": state.intensity,
            "reason": state.reason,
            "chapter_id": state.chapter_id,
            "timestamp": state.timestamp or datetime.now().isoformat(),
        }
        self.entries.append(entry)

    def get_latest(self) -> Optional[Dict[str, Any]]:
        """获取最新情绪"""
        if not self.entries:
            return None
        return self.entries[-1]

    def get_by_chapter(self, chapter_id: str) -> List[Dict[str, Any]]:
        """获取指定章节的情绪记录"""
        return [e for e in self.entries if e.get("chapter_id") == chapter_id]

    def to_dict(self) -> Dict[str, Any]:
        return {"entries": self.entries}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EmotionalHistory":
        return cls(entries=data.get("entries", []))


# ==================== 数据结构定义 ====================

@dataclass
class StaticSetting:
    """
    静态设定（不会变）
    角色的基础属性，在创作过程中保持稳定
    """
    name: str = ""                      # 姓名
    age: str = ""                       # 年龄/阶段（如"少年期"、"25岁"）
    gender: str = ""                    # 性别
    identity: str = ""                  # 身份（如"主角"、"反派"、"配角"）
    occupation: str = ""                # 职业/身份标签
    background: str = ""                # 背景故事
    personality: str = ""               # 性格关键词（逗号分隔，兼容旧格式）
    abilities: str = ""                 # 能力边界
    goals: str = ""                     # 核心目标
    flaws: str = ""                     # 缺陷/弱点
    speech_style: str = ""              # 说话风格
    appearance: str = ""                # 外貌描写

    # 性格画像（数值化）
    personality_profile: Dict[str, Any] = field(default_factory=dict)  # {traits: {...}, descriptions: {...}}

    # 扩展字段
    extra: Dict[str, str] = field(default_factory=dict)

    def set_personality_trait(self, dimension: str, value: int, description: str = "") -> None:
        """设置性格特质"""
        if "traits" not in self.personality_profile:
            self.personality_profile["traits"] = {}
        if "descriptions" not in self.personality_profile:
            self.personality_profile["descriptions"] = {}

        value = max(-5, min(5, value))
        self.personality_profile["traits"][dimension] = value
        if description:
            self.personality_profile["descriptions"][dimension] = description

    def get_personality_trait(self, dimension: str) -> int:
        """获取性格特质值"""
        return self.personality_profile.get("traits", {}).get(dimension, 0)

    def get_personality_summary(self) -> str:
        """获取性格摘要"""
        traits = self.personality_profile.get("traits", {})
        if not traits:
            return self.personality  # 回退到旧格式

        lines = []
        for dim, value in sorted(traits.items(), key=lambda x: -abs(x[1])):
            if value == 0:
                continue
            lines.append(f"{dim}({value:+d})")

        return "、".join(lines) if lines else self.personality


@dataclass
class DynamicState:
    """
    动态状态（会变）
    随剧情推进而变化的状态属性
    """
    current_location: str = ""          # 当前位置
    current_status: str = ""            # 当前状态（如"受伤"、"正常"、"失踪"）
    current_goal: str = ""              # 当前目标（可能随剧情变化）
    possessions: str = ""               # 当前持有物品
    relationships_status: str = ""      # 关系状态摘要
    growth_stage: str = ""              # 成长阶段
    last_appearance_chapter: str = ""   # 最后出场章节
    last_appearance_scene: str = ""     # 最后出场场景描述

    # 情绪系统（数值化）
    current_emotion: Dict[str, Any] = field(default_factory=dict)  # 当前情绪 {label, intensity, reason}
    emotion_history: Dict[str, Any] = field(default_factory=dict)  # 情绪历史 {entries: [...]}

    # 时间戳
    updated_at: str = ""
    # 扩展字段
    extra: Dict[str, str] = field(default_factory=dict)

    def set_emotion(self, label: str, intensity: int, reason: str = "", chapter_id: str = "") -> None:
        """设置当前情绪并记录历史"""
        now = datetime.now().isoformat()

        # 更新当前情绪
        self.current_emotion = {
            "label": label,
            "intensity": max(1, min(10, intensity)),
            "reason": reason,
            "chapter_id": chapter_id,
            "timestamp": now,
        }

        # 添加到历史
        if "entries" not in self.emotion_history:
            self.emotion_history["entries"] = []

        self.emotion_history["entries"].append({
            "label": label,
            "intensity": max(1, min(10, intensity)),
            "reason": reason,
            "chapter_id": chapter_id,
            "timestamp": now,
        })

        self.updated_at = now

    def get_emotion_display(self) -> str:
        """获取情绪显示文本"""
        if not self.current_emotion or not self.current_emotion.get("label"):
            return ""
        e = self.current_emotion
        text = f"{e['label']} (强度: {e['intensity']}/10)"
        if e.get("reason"):
            text += f" - {e['reason']}"
        return text


@dataclass
class Relationship:
    """
    关系网络中的单条关系
    """
    target_name: str = ""               # 目标角色名
    relation_type: str = ""             # 关系类型（如"师徒"、"父子"、"敌对"）
    description: str = ""               # 关系描述
    intensity: int = 5                  # 关系强度 1-10
    evolution: str = ""                 # 关系演变历史
    current_attitude: str = ""          # 当前态度


@dataclass
class RelationshipNetwork:
    """
    关系网络
    角色与其他角色的关系图谱
    """
    relationships: List[Relationship] = field(default_factory=list)

    def get_relation(self, target_name: str) -> Optional[Relationship]:
        """获取与指定角色的关系"""
        for r in self.relationships:
            if r.target_name == target_name:
                return r
        return None

    def add_or_update(self, relation: Relationship) -> None:
        """添加或更新关系"""
        existing = self.get_relation(relation.target_name)
        if existing:
            self.relationships.remove(existing)
        self.relationships.append(relation)

    def remove(self, target_name: str) -> bool:
        """移除关系"""
        for r in self.relationships:
            if r.target_name == target_name:
                self.relationships.remove(r)
                return True
        return False


@dataclass
class MemoryFragment:
    """
    记忆片段
    存储在向量库中的角色经历
    """
    id: str = ""
    chapter_id: str = ""                # 所属章节
    scene_description: str = ""         # 场景描述
    event_summary: str = ""             # 事件摘要
    emotional_impact: str = ""          # 情感影响
    importance: int = 5                 # 重要程度 1-10
    created_at: str = ""


@dataclass
class Character:
    """
    完整角色定义
    """
    id: str = ""                        # 唯一标识
    work_id: str = ""                   # 所属作品
    static: StaticSetting = field(default_factory=StaticSetting)
    dynamic: DynamicState = field(default_factory=DynamicState)
    relationships: RelationshipNetwork = field(default_factory=RelationshipNetwork)
    created_at: str = ""
    updated_at: str = ""
    # V2.1: 生命周期元数据
    tier: str = "E"                     # S/A/B/C/D/E 等级
    appearance_count: int = 0           # 出场次数
    first_appearance_chapter: int = 0   # 首次出场章节
    last_appearance_chapter: int = 0    # 最后出场章节
    status: str = "active"              # active/dormant/retired/dead
    role_type: str = "npc"              # main/supporting/temporary/npc
    importance_score: float = 0.0       # 重要度评分
    reusable: bool = True               # 是否可复用

    @property
    def name(self) -> str:
        return self.static.name

    @property
    def display_tier(self) -> str:
        labels = {"S": "主角", "A": "核心角色", "B": "重要配角",
                  "C": "卷配角", "D": "临时NPC", "E": "路人"}
        return labels.get(self.tier, self.tier)


# ==================== Prompt 注入生成器 ====================

class CharacterPromptBuilder:
    """
    构建 Prompt 注入内容
    在写作时将角色信息注入到提示词中
    """

    @staticmethod
    def build_static_prompt(character: Character) -> str:
        """构建静态设定 Prompt"""
        s = character.static
        if not s.name:
            return ""

        lines = [f"【{s.name}】角色设定"]

        if s.identity:
            lines.append(f"身份：{s.identity}")
        if s.age:
            lines.append(f"年龄：{s.age}")
        if s.gender:
            lines.append(f"性别：{s.gender}")
        if s.occupation:
            lines.append(f"职业：{s.occupation}")

        if s.background:
            lines.append(f"\n背景：{s.background}")

        # 性格画像（优先使用数值化）
        traits = s.personality_profile.get("traits", {})
        if traits:
            lines.append("\n性格画像：")
            # 按绝对值排序
            sorted_traits = sorted(traits.items(), key=lambda x: -abs(x[1]))
            for dim, value in sorted_traits:
                if value == 0:
                    continue
                desc = s.personality_profile.get("descriptions", {}).get(dim, "")
                if desc:
                    lines.append(f"  {dim}({value:+d}): {desc}")
                else:
                    lines.append(f"  {dim}({value:+d})")
        elif s.personality:
            lines.append(f"性格：{s.personality}")

        if s.abilities:
            lines.append(f"能力：{s.abilities}")
        if s.goals:
            lines.append(f"目标：{s.goals}")
        if s.flaws:
            lines.append(f"缺陷：{s.flaws}")
        if s.speech_style:
            lines.append(f"说话风格：{s.speech_style}")
        if s.appearance:
            lines.append(f"外貌：{s.appearance}")

        return "\n".join(lines)

    @staticmethod
    def build_dynamic_prompt(character: Character) -> str:
        """构建动态状态 Prompt"""
        d = character.dynamic
        if not any([d.current_location, d.current_status, d.current_goal,
                    d.growth_stage, d.current_emotion]):
            return ""

        lines = [f"【{character.name}】当前状态"]

        if d.current_location:
            lines.append(f"位置：{d.current_location}")
        if d.current_status:
            lines.append(f"状态：{d.current_status}")

        # 情绪（数值化）
        emotion_display = d.get_emotion_display()
        if emotion_display:
            lines.append(f"情绪：{emotion_display}")

        if d.current_goal:
            lines.append(f"当前目标：{d.current_goal}")
        if d.growth_stage:
            lines.append(f"成长阶段：{d.growth_stage}")
        if d.possessions:
            lines.append(f"持有物品：{d.possessions}")

        return "\n".join(lines)

    @staticmethod
    def build_relationships_prompt(character: Character) -> str:
        """构建关系网络 Prompt"""
        rels = character.relationships.relationships
        if not rels:
            return ""

        lines = [f"【{character.name}】关系网络"]

        for r in sorted(rels, key=lambda x: -x.intensity):
            attitude = f"（{r.current_attitude}）" if r.current_attitude else ""
            lines.append(f"- 与【{r.target_name}】：{r.relation_type}{attitude}")
            if r.description:
                lines.append(f"  描述：{r.description}")

        return "\n".join(lines)

    @staticmethod
    def build_full_prompt(
        character: Character,
        include_static: bool = True,
        include_dynamic: bool = True,
        include_relationships: bool = True,
    ) -> str:
        """构建完整角色 Prompt"""
        sections = []

        if include_static:
            static_prompt = CharacterPromptBuilder.build_static_prompt(character)
            if static_prompt:
                sections.append(static_prompt)

        if include_dynamic:
            dynamic_prompt = CharacterPromptBuilder.build_dynamic_prompt(character)
            if dynamic_prompt:
                sections.append(dynamic_prompt)

        if include_relationships:
            rel_prompt = CharacterPromptBuilder.build_relationships_prompt(character)
            if rel_prompt:
                sections.append(rel_prompt)

        return "\n\n".join(sections)

    @staticmethod
    def build_characters_prompt(
        characters: List[Character],
        include_static: bool = True,
        include_dynamic: bool = True,
        include_relationships: bool = False,  # 多角色时默认不包含关系
    ) -> str:
        """构建多角色 Prompt"""
        prompts = []
        for char in characters:
            prompt = CharacterPromptBuilder.build_full_prompt(
                char, include_static, include_dynamic, include_relationships
            )
            if prompt:
                prompts.append(prompt)
        return "\n\n---\n\n".join(prompts)


# ==================== 角色管理器 ====================

class CharacterManager:
    """
    角色管理器
    管理作品中的所有角色
    """

    def __init__(self, work_id: str):
        self.work_id = work_id
        self.characters: Dict[str, Character] = {}  # id -> Character

    def create_character(
        self,
        name: str,
        identity: str = "",
        **kwargs
    ) -> Character:
        """创建新角色"""
        import uuid
        char_id = f"char_{uuid.uuid4().hex[:8]}"
        now = datetime.now().isoformat()

        char = Character(
            id=char_id,
            work_id=self.work_id,
            static=StaticSetting(name=name, identity=identity, **{
                k: v for k, v in kwargs.items()
                if k in [f.name for f in StaticSetting.__dataclass_fields__.values()]
            }),
            dynamic=DynamicState(updated_at=now),
            relationships=RelationshipNetwork(),
            created_at=now,
            updated_at=now,
        )

        self.characters[char_id] = char
        return char

    def get_character(self, char_id: str) -> Optional[Character]:
        """获取角色"""
        return self.characters.get(char_id)

    def get_character_by_name(self, name: str) -> Optional[Character]:
        """通过名称获取角色"""
        for char in self.characters.values():
            if char.static.name == name:
                return char
        return None

    def list_characters(self) -> List[Character]:
        """列出所有角色"""
        return list(self.characters.values())

    def update_character(self, char: Character) -> None:
        """更新角色"""
        char.updated_at = datetime.now().isoformat()
        self.characters[char.id] = char

    def delete_character(self, char_id: str) -> bool:
        """删除角色"""
        if char_id in self.characters:
            del self.characters[char_id]
            return True
        return False

    def update_dynamic_state(
        self,
        char_id: str,
        **kwargs
    ) -> Optional[Character]:
        """更新角色动态状态"""
        char = self.get_character(char_id)
        if not char:
            return None

        for key, value in kwargs.items():
            if hasattr(char.dynamic, key):
                setattr(char.dynamic, key, value)

        char.dynamic.updated_at = datetime.now().isoformat()
        char.updated_at = char.dynamic.updated_at
        return char

    def add_relationship(
        self,
        char_id: str,
        target_name: str,
        relation_type: str,
        description: str = "",
        intensity: int = 5,
    ) -> Optional[Character]:
        """添加角色关系"""
        char = self.get_character(char_id)
        if not char:
            return None

        rel = Relationship(
            target_name=target_name,
            relation_type=relation_type,
            description=description,
            intensity=intensity,
        )
        char.relationships.add_or_update(rel)
        char.updated_at = datetime.now().isoformat()
        return char

    def to_dict(self) -> Dict[str, Any]:
        """序列化为字典"""
        return {
            "work_id": self.work_id,
            "characters": {
                char_id: self._char_to_dict(char)
                for char_id, char in self.characters.items()
            }
        }

    def from_dict(self, data: Dict[str, Any]) -> None:
        """从字典反序列化"""
        self.work_id = data.get("work_id", self.work_id)
        self.characters = {}

        for char_id, char_data in data.get("characters", {}).items():
            self.characters[char_id] = self._dict_to_char(char_data)

    @staticmethod
    def _char_to_dict(char: Character) -> Dict[str, Any]:
        """角色转字典"""
        return {
            "id": char.id,
            "work_id": char.work_id,
            "static": asdict(char.static),
            "dynamic": asdict(char.dynamic),
            "relationships": {
                "relationships": [asdict(r) for r in char.relationships.relationships]
            },
            "created_at": char.created_at,
            "updated_at": char.updated_at,
            # V2.1: lifecycle metadata
            "tier": char.tier,
            "appearance_count": char.appearance_count,
            "first_appearance_chapter": char.first_appearance_chapter,
            "last_appearance_chapter": char.last_appearance_chapter,
            "status": char.status,
            "role_type": char.role_type,
            "importance_score": char.importance_score,
            "reusable": char.reusable,
        }

    @staticmethod
    def _dict_to_char(data: Dict[str, Any]) -> Character:
        """字典转角色"""
        static_data = data.get("static", {})
        dynamic_data = data.get("dynamic", {})
        rel_data = data.get("relationships", {})

        return Character(
            id=data.get("id", ""),
            work_id=data.get("work_id", ""),
            static=StaticSetting(**static_data),
            dynamic=DynamicState(**dynamic_data),
            relationships=RelationshipNetwork(
                relationships=[
                    Relationship(**r) for r in rel_data.get("relationships", [])
                ]
            ),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
            # V2.1: lifecycle metadata (backward-compatible defaults)
            tier=data.get("tier", "E"),
            appearance_count=data.get("appearance_count", 0),
            first_appearance_chapter=data.get("first_appearance_chapter", 0),
            last_appearance_chapter=data.get("last_appearance_chapter", 0),
            status=data.get("status", "active"),
            role_type=data.get("role_type", "npc"),
            importance_score=data.get("importance_score", 0.0),
            reusable=data.get("reusable", True),
        )


# ==================== 角色记忆系统（向量库集成）====================

class CharacterMemorySystem:
    """
    角色记忆系统
    将角色经历存储到向量库，支持语义检索
    """

    TYPE_CHARACTER_MEMORY = "character_memory"

    def __init__(self, memory_system):
        """
        Args:
            memory_system: MemorySystem 实例
        """
        self.memory = memory_system

    def add_memory(
        self,
        work_id: str,
        char_id: str,
        char_name: str,
        chapter_id: str,
        scene_description: str,
        event_summary: str,
        emotional_impact: str = "",
        importance: int = 5,
    ) -> str:
        """
        添加角色记忆片段

        Args:
            work_id: 作品 ID
            char_id: 角色 ID
            char_name: 角色名称
            chapter_id: 章节 ID
            scene_description: 场景描述
            event_summary: 事件摘要
            emotional_impact: 情感影响
            importance: 重要程度 1-10

        Returns:
            记忆 ID
        """
        content = f"【{char_name}】{event_summary}"
        if scene_description:
            content = f"{scene_description}\n{content}"

        memory_id = self.memory.add_memory(
            work_id=work_id,
            memory_type=self.TYPE_CHARACTER_MEMORY,
            content=content,
            metadata={
                "char_id": char_id,
                "char_name": char_name,
                "chapter_id": chapter_id,
                "emotional_impact": emotional_impact,
                "importance": str(importance),
            },
        )

        return memory_id

    def search_memories(
        self,
        work_id: str,
        char_id: str,
        query: str,
        n_results: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        搜索角色相关记忆

        Args:
            work_id: 作品 ID
            char_id: 角色 ID
            query: 查询文本
            n_results: 返回数量

        Returns:
            记忆列表
        """
        results = self.memory.search(
            query=query,
            work_id=work_id,
            memory_types=[self.TYPE_CHARACTER_MEMORY],
            n_results=n_results,
        )

        # 过滤只返回该角色的记忆
        filtered = []
        for r in results:
            if r.get("metadata", {}).get("char_id") == char_id:
                filtered.append(r)

        return filtered

    def get_character_context(
        self,
        work_id: str,
        char_name: str,
        query: str = "",
        max_memories: int = 5,
    ) -> str:
        """
        获取角色上下文（用于 Prompt 注入）

        Args:
            work_id: 作品 ID
            char_name: 角色名称
            query: 查询文本（可选，默认用角色名）
            max_memories: 最大记忆数量

        Returns:
            格式化的角色记忆上下文
        """
        if not query:
            query = f"{char_name}的经历和成长"

        results = self.memory.search(
            query=query,
            work_id=work_id,
            memory_types=[self.TYPE_CHARACTER_MEMORY],
            n_results=max_memories,
        )

        # 过滤该角色的记忆
        memories = [
            r for r in results
            if r.get("metadata", {}).get("char_name") == char_name
        ]

        if not memories:
            return ""

        lines = [f"【{char_name}】相关经历"]
        for m in memories:
            lines.append(f"- {m['content']}")

        return "\n".join(lines)

    def delete_character_memories(
        self,
        work_id: str,
        char_id: str,
    ) -> int:
        """
        删除角色的所有记忆

        Args:
            work_id: 作品 ID
            char_id: 角色 ID

        Returns:
            删除数量
        """
        # 获取该角色的所有记忆
        all_memories = self.memory.list_memories(
            work_id=work_id,
            memory_type=self.TYPE_CHARACTER_MEMORY,
        )

        to_delete = [
            m["id"] for m in all_memories
            if m.get("metadata", {}).get("char_id") == char_id
        ]

        if not to_delete:
            return 0

        # 逐个删除
        for mem_id in to_delete:
            self.memory.collection.delete(ids=[mem_id])

        return len(to_delete)
