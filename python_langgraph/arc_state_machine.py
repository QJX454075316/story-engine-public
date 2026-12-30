"""
Arc State Machine (P9) — replaces percentage-based arc progress with semantic states.

Instead of "character arc at 42%", the system now knows "character is in ABYSS".
Mystery arcs use: SEARCHING → FIRST_CLUE → FALSE_LEAD → BREAKTHROUGH → TRUTH_REVEALED → RESOLUTION
Character arcs use: PLANNED → CALL_TO_ACTION → CROSSING_THRESHOLD → TRIALS → ABYSS → TRANSFORMATION → ATONEMENT → RETURN
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class MysteryState(Enum):
    SEARCHING = "searching"
    FIRST_CLUE = "first_clue"
    FALSE_LEAD = "false_lead"
    BREAKTHROUGH = "breakthrough"
    TRUTH_REVEALED = "truth_revealed"
    RESOLUTION = "resolution"


class CharacterArcState(Enum):
    PLANNED = "planned"
    CALL_TO_ACTION = "call_to_action"
    CROSSING_THRESHOLD = "crossing_threshold"
    TRIALS = "trials"
    ABYSS = "abyss"
    TRANSFORMATION = "transformation"
    ATONEMENT = "atonement"
    RETURN = "return"


MYSTERY_STATE_ORDER = [s.value for s in MysteryState]
CHARACTER_ARC_STATE_ORDER = [s.value for s in CharacterArcState]

DEFAULT_STATES = {
    "mystery_arc": "searching",
    "character_arc": "planned",
    "conflict_arc": "latent",
    "relationship_arc": "陌生",
    "plot_arc": "planned",
}

CHARACTER_ARC_DESCRIPTIONS = {
    "planned": "角色尚未被卷入核心冲突，仍处于日常状态中",
    "call_to_action": "角色收到召唤，面临是否踏入冒险的抉择",
    "crossing_threshold": "角色跨越门槛，正式进入新世界/新状态",
    "trials": "角色正经历一系列考验和挑战，能力持续提升",
    "abyss": "角色遭遇重大危机或创伤，处于最低谷",
    "transformation": "角色从深渊中汲取教训，发生根本性转变",
    "atonement": "角色以新的认知弥补过去的错误",
    "return": "角色完成转变，以新的姿态回归日常",
}

MYSTERY_DESCRIPTIONS = {
    "searching": "谜团初现，角色开始寻找线索",
    "first_clue": "发现第一条关键线索，调查方向确立",
    "false_lead": "被误导性线索引入歧途，调查陷入困境",
    "breakthrough": "关键突破出现，真相开始浮出水面",
    "truth_revealed": "真相大白，谜团的核心秘密被揭开",
    "resolution": "谜团解决，所有线索收束，影响得到处理",
}

# ============================================================
# v6 Genre-specific arc states
# ============================================================


class RomanceArcState(Enum):
    ATTRACTION = "attraction"
    UNCERTAINTY = "uncertainty"
    CONFESSION = "confession"
    TRIAL = "trial"
    DEEPENING = "deepening"
    COMMITMENT = "commitment"


class FantasyArcState(Enum):
    AWAKENING = "awakening"
    TRAINING = "training"
    QUEST = "quest"
    CONFLICT = "conflict"
    ALLIANCE = "alliance"
    CLIMAX = "climax"
    RESOLUTION = "resolution"


class SciFiArcState(Enum):
    DISCOVERY = "discovery"
    THREAT = "threat"
    ESCALATION = "escalation"
    STRATEGY = "strategy"
    SHOWDOWN = "showdown"
    AFTERMATH = "aftermath"


class HistoricalArcState(Enum):
    CONTEXT = "context"
    INCITING = "inciting"
    STRUGGLE = "struggle"
    TURNING_POINT = "turning_point"
    RESOLUTION = "resolution"
    LEGACY = "legacy"


ROMANCE_ARC_DESCRIPTIONS = {
    "attraction": "两人初次相遇，产生初步吸引",
    "uncertainty": "关系不确定期，误会与试探交织",
    "confession": "一方或双方表白，关系正式确立",
    "trial": "外部压力或内部矛盾考验两人关系",
    "deepening": "经历考验后感情更加深厚，彼此理解加深",
    "commitment": "关系进入稳定期，相互承诺",
}

FANTASY_ARC_DESCRIPTIONS = {
    "awakening": "主角觉醒特殊能力或得知天命",
    "training": "跟随导师或独自修行，掌握力量",
    "quest": "踏上远征，追寻目标或对抗黑暗势力",
    "conflict": "与敌对势力展开多轮交锋",
    "alliance": "联合各方力量，组建联盟",
    "climax": "最终决战，正邪力量全面碰撞",
    "resolution": "战争终结，世界恢复平衡，建立新秩序",
}

SCIFI_ARC_DESCRIPTIONS = {
    "discovery": "发现新技术/外星文明/未知威胁",
    "threat": "威胁逐渐明朗化，紧张感上升",
    "escalation": "敌对行动升级，局势恶化",
    "strategy": "制定应对策略，集结资源和力量",
    "showdown": "与对手展开最终对决",
    "aftermath": "处理后果，技术/文明的走向确定",
}

HISTORICAL_ARC_DESCRIPTIONS = {
    "context": "展现时代背景，角色融入历史环境",
    "inciting": "触发事件将角色卷入历史洪流",
    "struggle": "在各方势力间挣扎求存，经历磨难",
    "turning_point": "关键时刻的抉择，改变角色命运",
    "resolution": "冲突化解，角色的历史定位确定",
    "legacy": "角色对后世的影响，历史评价",
}

# Update DEFAULT_STATES for new arc types
DEFAULT_STATES.update({
    "romance_arc": "attraction",
    "fantasy_arc": "awakening",
    "scifi_arc": "discovery",
    "historical_arc": "context",
})


@dataclass
class TransitionRule:
    from_state: str
    to_state: str
    required_events: List[str]
    conditions: Dict[str, Any] = field(default_factory=dict)
    description: str = ""

    def to_dict(self) -> dict:
        return {
            "from_state": self.from_state, "to_state": self.to_state,
            "required_events": self.required_events, "conditions": self.conditions,
            "description": self.description,
        }


DEFAULT_MYSTERY_RULES = [
    TransitionRule("searching", "first_clue", ["revelation"],
                   description="首次获得关键线索"),
    TransitionRule("first_clue", "false_lead", ["misdirection"],
                   description="被误导性信息引入歧途"),
    TransitionRule("false_lead", "breakthrough", ["revelation"],
                   description="排除干扰后获得真正突破"),
    TransitionRule("breakthrough", "truth_revealed", ["revelation"],
                   description="核心真相被揭示"),
    TransitionRule("truth_revealed", "resolution", ["plot"],
                   description="谜团收束，影响得到处理"),
]

DEFAULT_CHARACTER_RULES = [
    TransitionRule("planned", "call_to_action", ["goal_update"],
                   description="角色收到行动召唤"),
    TransitionRule("call_to_action", "crossing_threshold", ["goal_update", "physical_change"],
                   description="角色跨越门槛进入新阶段"),
    TransitionRule("crossing_threshold", "trials", ["emotional_shift", "goal_update"],
                   description="角色开始经历一系列考验"),
    TransitionRule("trials", "abyss", ["trauma_event", "emotional_shift"],
                   description="角色遭遇重大危机"),
    TransitionRule("abyss", "transformation", ["growth_milestone"],
                   description="角色从低谷中获得成长"),
    TransitionRule("transformation", "atonement", ["growth_milestone", "goal_update"],
                   description="角色以新姿态弥补过去"),
    TransitionRule("atonement", "return", ["growth_milestone", "goal_update"],
                   description="角色完成转变回归日常"),
]


class ArcStateMachine:
    """Manages semantic state transitions for story arcs."""

    def __init__(self, db=None):
        self._db = db
        self._custom_rules: Dict[str, List[TransitionRule]] = {}

    def register_arc(self, arc_id: str, arc_type: str, initial_state: str = None) -> str:
        state = initial_state or DEFAULT_STATES.get(arc_type, "planned")
        if self._db:
            self._db.record_arc_state(arc_id, state, arc_type, 0)
        return state

    def evaluate_transition(
        self,
        arc_id: str,
        arc_type: str,
        events: List[dict],
        current_state: str,
        chapter_id: int,
    ) -> Optional[str]:
        rules = self._get_rules(arc_type)
        event_types = set()
        for e in events:
            et = e.get("event_type", "") if isinstance(e, dict) else getattr(e, "event_type", "")
            et2 = e.get("type", "") if isinstance(e, dict) else ""
            if et:
                event_types.add(et)
            if et2:
                event_types.add(et2)

        for rule in rules:
            if rule.from_state != current_state:
                continue
            if any(req in event_types for req in rule.required_events):
                if self._check_conditions(rule.conditions, events):
                    if self._db:
                        self._db.record_arc_state(arc_id, rule.to_state, arc_type, chapter_id)
                    return rule.to_state

        return None

    def get_current_state(self, arc_id: str) -> Optional[str]:
        if not self._db:
            return None
        history = self._db.get_arc_state_history(arc_id, limit=1)
        return history[0]["state_name"] if history else None

    def get_state_prompt(self, arc_id: str, arc_type: str = "character_arc") -> str:
        state = self.get_current_state(arc_id) or DEFAULT_STATES.get(arc_type, "planned")
        if arc_type == "mystery_arc":
            desc = MYSTERY_DESCRIPTIONS.get(state, state)
        else:
            desc = CHARACTER_ARC_DESCRIPTIONS.get(state, state)
        return f"当前弧线状态: {state} — {desc}"

    def get_state_summary(self) -> Dict[str, str]:
        if not self._db:
            return {}
        summaries = {}
        history = self._db.get_all_arc_states()
        for h in history:
            arc_id = h.get("arc_id", "")
            state = h.get("state_name", "")
            arc_type = h.get("state_type", "character_arc")
            if arc_type == "mystery_arc":
                desc = MYSTERY_DESCRIPTIONS.get(state, state)
            else:
                desc = CHARACTER_ARC_DESCRIPTIONS.get(state, state)
            summaries[arc_id] = f"{state} — {desc}"
        return summaries

    def get_state_history(self, arc_id: str) -> List[dict]:
        if not self._db:
            return []
        return self._db.get_arc_state_history(arc_id)

    def _get_rules(self, arc_type: str) -> List[TransitionRule]:
        if arc_type in self._custom_rules:
            return self._custom_rules[arc_type]
        if arc_type == "mystery_arc":
            return DEFAULT_MYSTERY_RULES
        if arc_type == "character_arc":
            return DEFAULT_CHARACTER_RULES
        return DEFAULT_CHARACTER_RULES

    def _check_conditions(self, conditions: dict, events: List[dict]) -> bool:
        if not conditions:
            return True
        for key, threshold in conditions.items():
            for e in events:
                val = e.get(key, 0) if isinstance(e, dict) else getattr(e, key, 0)
                if isinstance(val, (int, float)) and val >= threshold:
                    return True
        return False

    def set_custom_rules(self, arc_type: str, rules: List[TransitionRule]) -> None:
        self._custom_rules[arc_type] = rules
