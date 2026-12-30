# character_brain.py

import json
import random
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from enum import Enum
from .character import CharacterPromptBuilder, Character
from ..memory.memory import MemorySystem
from .character_profile import CharacterProfile
from .decision_model import DecisionModel, Decision
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("character.character_brain")



class DecisionMode(Enum):
    """v6.5: 角色决策模式"""
    PRINCIPLE_DRIVEN = "principle_driven"
    EMOTION_DRIVEN = "emotion_driven"
    UTILITY_DRIVEN = "utility_driven"
    IMPULSIVE = "impulsive"
    STRATEGIC = "strategic"


@dataclass
class CharacterValues:
    """v6.5: 角色核心价值观"""
    core_values: List[str] = field(default_factory=list)
    fear: str = ""
    motivation: str = ""
    preference: str = ""
    decision_mode: str = DecisionMode.EMOTION_DRIVEN.value
    red_lines: List[str] = field(default_factory=list)
    soft_spots: List[str] = field(default_factory=list)


@dataclass
class CharacterDecision:
    """v6.5: 角色决策输出结构"""
    action: str = ""
    dialogue: str = ""
    reasoning: str = ""
    emotion_changes: Dict[str, float] = field(default_factory=dict)
    values_invoked: List[str] = field(default_factory=list)
    decision_mode_used: str = ""
    conflict_escalation: float = 0.0
    relationship_impact: Dict[str, float] = field(default_factory=dict)
    inner_monologue: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action, "dialogue": self.dialogue,
            "reasoning": self.reasoning, "emotion_changes": self.emotion_changes,
            "values_invoked": self.values_invoked,
            "decision_mode_used": self.decision_mode_used,
            "conflict_escalation": self.conflict_escalation,
            "relationship_impact": self.relationship_impact,
            "inner_monologue": self.inner_monologue,
        }


class CharacterBrain:
    """
    角色大脑（决策引擎）
    """

    def __init__(self, llm, memory_system: MemorySystem):
        self.llm = llm
        self.memory = memory_system

    def decide_action(
        self,
        character: Character,
        plot: Dict[str, Any],
        work_id: str
    ) -> Dict[str, Any]:
        """
        核心决策函数
        """

        # 1️⃣ 构建角色上下文
        char_prompt = CharacterPromptBuilder.build_full_prompt(character)

        # 2️⃣ 获取记忆
        memory_context = self.memory.get_character_context(
            work_id=work_id,
            char_name=character.name
        )

        # 3️⃣ 构建决策Prompt
        plot_desc = plot.get("description", "")
        plot_goal = plot.get("goal", "")
        plot_conflict = plot.get("conflict", "")
        plot_events = plot.get("events", [])

        prompt = f"""你正在扮演小说角色，请根据角色设定做出决策。

{char_prompt}

{memory_context}

【当前剧情】
{"场景描述：" + plot_desc if plot_desc else ""}
{"目标：" + plot_goal if plot_goal else ""}
{"冲突：" + plot_conflict if plot_conflict else ""}
{"可选事件：" + chr(10).join(["- " + str(e) for e in plot_events]) if plot_events else ""}

请你：
1. 选择一个最符合角色性格的行为
2. 生成一句符合角色说话风格的台词
3. 解释原因（结合性格 + 情绪 + 记忆）
4. 给出情绪状态变化

必须严格返回JSON格式，不要包含其他内容：
{{
  "action": "角色采取的行动",
  "dialogue": "角色说的话",
  "reasoning": "做出此决策的原因",
  "emotion_changes": {{"情绪名": 变化值}}
}}

示例：
{{
  "action": "拔剑挡在同伴身前",
  "dialogue": "想动他，先过我这关。",
  "reasoning": "虽然实力悬殊，但保护同伴是我的底线",
  "emotion_changes": {{"勇气": 2, "紧张": 1}}
}}"""

        try:
            result = self.llm(prompt)
            _logger.info(f"LLM raw response: {result[:500] if result else 'None'}...")
            # 尝试提取 JSON
            decision = self._extract_json(result)
            _logger.info(f"Parsed decision: {decision}")
        except Exception as e:
            _logger.error(f"LLM error: {e}")
            import traceback
            traceback.print_exc()
            decision = self._fallback_decision(plot)

        return decision

    def _extract_json(self, text: str) -> Dict[str, Any]:
        """从文本中提取 JSON"""
        from ..core.json_utils import extract_json

        if not text:
            raise ValueError("Empty response from LLM")

        result = extract_json(text)
        if result is not None and isinstance(result, dict):
            return result

        _logger.error(f"Failed to extract JSON from: {text[:200]}...")
        raise ValueError("Failed to extract JSON from response")

    def _fallback_decision(self, plot: Dict[str, Any]) -> Dict[str, Any]:
        """兜底决策（防止模型解析失败）"""
        events = plot.get("events", [])
        return {
            "action": random.choice(events) if events else "观察局势，等待时机",
            "dialogue": "...",
            "reasoning": "模型解析失败，采用默认决策",
            "emotion_changes": {}
        }


class DeepCharacterBrain:
    """
    Deep Character Brain (分析层) — V3.2 3-layer: Analysis→Decision→Behavior.

    Layer 1 (本层): 目标分析 + 记忆检索 + 情绪分析 → CharacterIntent
    Layer 2 (DecisionModel): Intent → Action → StructuredDecision
    Layer 3 (BehaviorGenerator): Action → 文本表现 → WriterAgent 注入

    Uses all 5 memory layers, goal system, and conflict awareness.
    """

    def __init__(self, llm_fn, memory_manager, goal_manager, conflict_manager,
                 context_engine=None):
        """
        Args:
            llm_fn: callable(system, user) -> str
            memory_manager: CharacterMemoryManager (5-layer)
            goal_manager: GoalManager
            conflict_manager: ConflictManager
            context_engine: NarrativeContextEngine (optional, for budget control)
        """
        self.llm_fn = llm_fn
        self.memory = memory_manager
        self.goals = goal_manager
        self.conflicts = conflict_manager
        self.context_engine = context_engine
        # V4.0: plot/foreshadow awareness
        self.plot_stage = {}
        self.foreshadow_state: List[dict] = []
        self.tension_level: float = 50.0

    def decide_action(self, character, story_state, work_id: str) -> dict:
        """
        Full autonomous decision for a character.
        Uses 5-layer memory, active goals, and conflicts.
        """
        char_prompt = CharacterPromptBuilder.build_full_prompt(character)

        # Get structured memory context from all 5 layers
        memory_text = self._get_rich_memory(character.name, work_id)

        # Get goals
        goals_text = self._get_goals_text(work_id, character.id or character.name)

        # Get conflicts
        conflicts_text = self._get_conflicts_text(work_id, character.id or character.name)

        # V4.0: plot/foreshadow/tension awareness
        v4_context = ""
        if self.plot_stage:
            v4_context += f"\n当前剧情阶段: {self.plot_stage.get('name','')} - {self.plot_stage.get('objective','')}"
        if self.foreshadow_state:
            v4_context += f"\n待回收伏笔: {len(self.foreshadow_state)}个"
        if self.tension_level:
            v4_context += f"\n当前张力: {self.tension_level:.0f}/100"

        # Build decision prompt
        system = "你是角色自主决策引擎。基于角色的完整背景、记忆、目标和当前冲突，决定角色下一步行动。"
        user = f"""{char_prompt}

{memory_text}

{goals_text}

{conflicts_text}

【当前故事状态】
张力: {getattr(story_state, 'tension', 50)}/100
阶段: {getattr(story_state, 'arc_stage', 'unknown')}

请决定这个角色下一步的行动。返回严格JSON：
{{"action": "具体行动描述", "dialogue": "角色说的话", "reasoning": "决策推理（结合目标、记忆、冲突）", "emotion_changes": {{"情绪名": 变化值}}, "goal_update": {{"goal_id": "目标ID", "progress_delta": 0.1}}, "conflict_escalation": {{"conflict_id": "冲突ID", "delta": 1}}}}"""

        try:
            response = self.llm_fn(system, user)
            return self._extract_json(response)
        except Exception as e:
            _logger.error(f"LLM error: {e}")
            return self._fallback_decision(character)

    def generate_inner_monologue(self, character_id: str, context: str = "",
                                 work_id: str = "") -> str:
        """Generate first-person inner thoughts."""
        memory_text = self._get_rich_memory(character_id, work_id)
        goals = self.goals.get_goal_narrative(work_id, character_id) if work_id else ""

        system = "你是角色的内心独白生成器。以第一人称视角，写出角色此刻的内心想法。"
        user = f"""角色: {character_id}
{goals}
记忆:
{memory_text}
情境: {context}

请以第一人称写出2-3句内心独白。只返回独白内容，不要其他。"""

        try:
            return self.llm_fn(system, user).strip()
        except Exception as e:
            _logger.error(f"Monologue error: {e}")
            return "..."

    def react_to_event(self, character_id: str, event: dict,
                       work_id: str) -> dict:
        """Compute character reaction to a new plot event."""
        event_desc = event.get("description", str(event))
        memory_text = self._get_rich_memory(character_id, work_id)

        system = "你是角色反应引擎。分析角色对事件的情绪反应和行为倾向。"
        user = f"""角色: {character_id}
记忆:
{memory_text}
事件: {event_desc}

请分析角色对此事件的反应：
{{
  "emotional_impact": "情绪影响描述",
  "emotion_changes": {{"情绪": 变化值}},
  "behavioral_tendency": "逃避/对抗/观察/利用/帮助",
  "thoughts": "角色第一时间的想法",
  "would_act": true/false
}}"""

        try:
            return self._extract_json(self.llm_fn(system, user))
        except Exception as e:
            _logger.error(f"React error: {e}")
            return {"emotional_impact": "未知", "behavioral_tendency": "观察"}

    def suggest_goal(self, character, story_state, work_id: str) -> dict:
        """Propose a new goal based on current situation."""
        char_prompt = CharacterPromptBuilder.build_full_prompt(character)
        existing = self.goals.get_character_goals(work_id, character.id or character.name)
        existing_text = "\n".join(
            f"- [{g.status}] {g.title}" for g in existing
        )

        system = "你是角色目标顾问。为角色建议一个符合其性格和当前处境的新目标。"
        user = f"""{char_prompt}
现有目标:
{existing_text or '无'}
当前张力: {getattr(story_state, 'tension', 50)}
故事阶段: {getattr(story_state, 'arc_stage', 'unknown')}

建议一个新目标，返回JSON：
{{"title": "...", "description": "...", "priority": 1-3, "category": "short_term/long_term/lifelong", "motivation": "..."}}"""

        try:
            return self._extract_json(self.llm_fn(system, user))
        except Exception as e:
            _logger.error(f"Suggest goal error: {e}")
            return {}

    # ================================================================
    # V5.0: Delegate to CharacterMind for unified snapshot
    def get_character_mind(self, character_id: str, character_name: str = "") -> "CharacterMind":
        try:
            from .character_mind import CharacterMind
            mind = CharacterMind(character_id=character_id, name=character_name)
            mind.tension_level = self.tension_level
            mind.plot_stage = self.plot_stage
            return mind
        except Exception:
            return None

    # P2: Profile-driven decision (v6 Character Brain integration)
    # ================================================================

    def decide_with_profile(self, profile: CharacterProfile,
                            situation: str,
                            goals: Optional[List[dict]] = None,
                            conflicts: Optional[List[dict]] = None,
                            context: Optional[dict] = None) -> Decision:
        """
        Use DecisionModel + CharacterProfile to decide the character's next action.
        Replaces the raw LLM prompt approach with structured personality-driven decisions.
        """
        model = DecisionModel(llm_fn=self.llm_fn)
        return model.decide(profile, situation, goals=goals, conflicts=conflicts, context=context)

    def decide_all_with_profiles(self, profiles: List[CharacterProfile],
                                 situation: str,
                                 context: Optional[dict] = None) -> List[Decision]:
        """Decide actions for all characters in a scene using their profiles."""
        model = DecisionModel(llm_fn=self.llm_fn)
        return model.decide_all(profiles, situation, context=context)

    # ================================================================
    # Internal helpers
    # ================================================================

    def _get_rich_memory(self, character_id: str, work_id: str) -> str:
        if not self.memory or not work_id:
            return "【记忆】暂无"
        try:
            ctx = self.memory.get_character_context(character_id, query="")
            return f"【记忆】\n{ctx}" if ctx else "【记忆】暂无"
        except Exception:
            return "【记忆】暂无"

    def _get_goals_text(self, work_id: str, character_id: str) -> str:
        if not self.goals or not work_id:
            return "【目标】暂无"
        try:
            narrative = self.goals.get_goal_narrative(work_id, character_id)
            return f"【目标】\n{narrative}"
        except Exception:
            return "【目标】暂无"

    def _get_conflicts_text(self, work_id: str, character_id: str) -> str:
        if not self.conflicts or not work_id:
            return "【冲突】暂无"
        try:
            conflicts = self.conflicts.get_active_conflicts(work_id, character_id=character_id)
            if not conflicts:
                return "【冲突】暂无"
            lines = ["【冲突】"]
            for c in conflicts[:3]:
                lines.append(
                    f"  - {c.title} [{c.status}] 升级等级: {c.escalation_level}/10"
                )
            return "\n".join(lines)
        except Exception:
            return "【冲突】暂无"

    def _extract_json(self, text: str) -> dict:
        from ..core.json_utils import extract_json

        if not text:
            raise ValueError("Empty response")

        result = extract_json(text)
        if result is not None and isinstance(result, dict):
            return result

        raise ValueError(f"Failed to extract JSON from: {text[:200]}")

    def _fallback_decision(self, character) -> dict:
        name = getattr(character, 'name', '角色')
        return {
            "action": "审视局势，等待最佳时机",
            "dialogue": "...",
            "reasoning": f"{name}在思考当前的处境",
            "emotion_changes": {},
            "goal_update": None,
            "conflict_escalation": None,
        }


