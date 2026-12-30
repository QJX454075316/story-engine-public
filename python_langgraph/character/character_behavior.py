"""
Character Behavior System — defines how characters act, speak, and change.

Replaces flat personality strings with structured behavioral constraints
that the WriterAgent and BehaviorValidator can enforce.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


# ============================================================
# Sub-components
# ============================================================

@dataclass
class SpeechPattern:
    """Defines how a character talks — layered: identity > information > style."""
    avg_sentence_length: int = 12
    curse_probability: float = 0.0          # 0.0–1.0
    explain_reasoning: bool = True          # whether they explain their logic
    metaphor_frequency: float = 0.2         # 0.0–1.0, fraction of dialogue using metaphor
    likes_statistics: bool = False
    emotional_words: str = "medium"         # low / medium / high
    vocabulary_traits: List[str] = field(default_factory=list)
    professional_terminology_first: bool = True  # prioritize professional terms over literary expression

    def to_dict(self) -> dict:
        return {
            "avg_sentence_length": self.avg_sentence_length,
            "curse_probability": self.curse_probability,
            "explain_reasoning": self.explain_reasoning,
            "metaphor_frequency": self.metaphor_frequency,
            "likes_statistics": self.likes_statistics,
            "emotional_words": self.emotional_words,
            "vocabulary_traits": self.vocabulary_traits,
            "professional_terminology_first": self.professional_terminology_first,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "SpeechPattern":
        # handle old 'uses_metaphor' field migration
        if "uses_metaphor" in d and "metaphor_frequency" not in d:
            d["metaphor_frequency"] = 0.8 if d.pop("uses_metaphor") else 0.1
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_prompt(self) -> str:
        """
        Who→Want→Act→Speak: language is the LAST layer.
        Emphasizes: information delivery > style.
        """
        rules = []

        # Layer 1: Information priority (most important)
        rules.append(f"信息优先: 传递事实>展示风格")

        # Layer 2: Professional foundation
        if self.professional_terminology_first:
            rules.append("结论优先使用专业术语,文学化表达仅作补充")

        # Layer 3: Sentence rhythm
        rules.append(f"句子长度: 约{self.avg_sentence_length}字")

        # Layer 4: Style frequencies (with explicit rate limits)
        if self.metaphor_frequency > 0.3:
            rules.append(f"比喻频率: 约{self.metaphor_frequency:.0%}的对话可含比喻(非每句)")
        elif self.metaphor_frequency > 0:
            rules.append(f"偶尔使用比喻(约{self.metaphor_frequency:.0%}对话)")

        if self.curse_probability > 0.1:
            rules.append(f"粗口概率: {self.curse_probability:.0%}")

        if not self.explain_reasoning:
            rules.append("不解释行为逻辑")

        if self.likes_statistics:
            rules.append("表达中偏好引用数据(适当使用)")

        if self.emotional_words == "low":
            rules.append("情绪用词克制")
        elif self.emotional_words == "high":
            rules.append("情绪表达外放(非每句都强烈)")

        if self.vocabulary_traits:
            rules.append(f"用词特点: {', '.join(self.vocabulary_traits)}")

        # Layer 5: Stress modifiers
        rules.append("压力升高时比喻频率可提升至平时的2-3倍")

        return " | ".join(rules)


@dataclass
class BehavioralDecisionModel:
    """Defines priority ordering for character decisions.

    scene_priorities defines what the character cares about IN ORDER
    when under pressure in a scene. Example for a suspect:
    ["生存", "隐藏秘密", "维持形象", "艺术表达"]
    """
    priority: List[str] = field(default_factory=list)     # moral/value priorities
    scene_priorities: List[str] = field(default_factory=list)  # in-scene goal ordering (survival > secrets > image > expression)
    decision_speed: str = "moderate"        # impulsive / moderate / deliberative
    risk_tolerance: str = "moderate"        # low / moderate / high

    def to_dict(self) -> dict:
        return {
            "priority": self.priority,
            "scene_priorities": self.scene_priorities,
            "decision_speed": self.decision_speed,
            "risk_tolerance": self.risk_tolerance,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "BehavioralDecisionModel":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_prompt(self) -> str:
        parts = []

        # Layer 1: Scene priorities (GOAL — most important for behavior)
        if self.scene_priorities:
            parts.append(f"场景目标顺序: {' > '.join(self.scene_priorities)}(前面的优先级远高于后面的)")
        elif self.priority:
            parts.append(f"价值优先级: {' > '.join(self.priority)}")

        # Layer 2: Core values
        if self.priority:
            parts.append(f"核心价值观: {' > '.join(self.priority)}")

        # Layer 3: Decision style
        speed_label = {"impulsive": "冲动型(快速反应)", "deliberative": "深思熟虑型(权衡后行动)"}.get(self.decision_speed, "中等")
        parts.append(f"决策风格: {speed_label}")
        risk_label = {"low": "低(优先安全)", "high": "高(敢冒险)"}.get(self.risk_tolerance, "中等")
        parts.append(f"风险偏好: {risk_label}")

        return " | ".join(parts)


@dataclass
class Trigger:
    """A condition → escalating behavior_tendency mapping.

    escalation_steps defines a ladder of responses from mild→extreme,
    so the character escalates only when pushed, not on first contact.
    Example: ["回避细节", "模糊回答", "艺术包装", "反守为攻"]
    """
    condition: str
    behavior_tendency: str          # default/first response (backwards compat)
    escalation_steps: List[str] = field(default_factory=list)  # ladder: mild → extreme
    intensity: int = 5

    def to_dict(self) -> dict:
        return {
            "condition": self.condition,
            "behavior_tendency": self.behavior_tendency,
            "escalation_steps": self.escalation_steps,
            "intensity": self.intensity,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Trigger":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def get_step(self, pressure_level: int) -> str:
        """Return the appropriate behavior for a given pressure level (1-10)."""
        if not self.escalation_steps:
            return self.behavior_tendency
        # Map pressure 1-10 to escalation step index
        idx = min(len(self.escalation_steps) - 1, pressure_level // 3)
        return self.escalation_steps[max(0, idx)]


@dataclass
class StressResponse:
    """How behavior changes under high stress."""
    threshold: int = 7
    behavioral_distortion: str = ""
    regression_target: str = ""

    def to_dict(self) -> dict:
        return {"threshold": self.threshold, "behavioral_distortion": self.behavioral_distortion, "regression_target": self.regression_target}

    @classmethod
    def from_dict(cls, d: dict) -> "StressResponse":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_prompt(self) -> str:
        if not self.behavioral_distortion:
            return "压力下无明显行为扭曲"
        parts = [f"压力阈值{self.threshold}/10时: {self.behavioral_distortion}"]
        if self.regression_target:
            parts.append(f"极端压力下退行至: {self.regression_target}")
        return " | ".join(parts)


@dataclass
class GrowthRules:
    """Trajectory rules for character growth arc."""
    arc_stage_triggers: Dict[str, str] = field(default_factory=dict)
    learning_rate: float = 0.3
    positive_growth_direction: str = ""
    regression_risks: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"arc_stage_triggers": self.arc_stage_triggers, "learning_rate": self.learning_rate, "positive_growth_direction": self.positive_growth_direction, "regression_risks": self.regression_risks}

    @classmethod
    def from_dict(cls, d: dict) -> "GrowthRules":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_prompt(self) -> str:
        parts = []
        if self.positive_growth_direction:
            parts.append(f"成长方向: {self.positive_growth_direction}")
        if self.arc_stage_triggers:
            stages = ", ".join(f"{k}→{v}" for k, v in self.arc_stage_triggers.items())
            parts.append(f"阶段触发: {stages}")
        if self.regression_risks:
            parts.append(f"退行风险: {', '.join(self.regression_risks)}")
        return " | ".join(parts) if parts else ""


# ============================================================
# Main data class
# ============================================================

@dataclass
class CharacterBehavior:
    """Complete behavioral blueprint for a single character.

    Four-layer model: Who → Want → Act → Speak
    Identity and goals drive behavior, not speech quirks.
    """
    character_id: str
    professional_identity: str = ""         # Who: 法医/刑警/画家/...
    speech_pattern: SpeechPattern = field(default_factory=SpeechPattern)
    decision_model: BehavioralDecisionModel = field(default_factory=BehavioralDecisionModel)
    triggers: List[Trigger] = field(default_factory=list)
    forbidden_actions: List[str] = field(default_factory=list)
    stress_response: StressResponse = field(default_factory=StressResponse)
    mistake_patterns: List[str] = field(default_factory=list)
    growth_rules: GrowthRules = field(default_factory=GrowthRules)

    def to_dict(self) -> dict:
        return {
            "character_id": self.character_id,
            "professional_identity": self.professional_identity,
            "speech_pattern": self.speech_pattern.to_dict(),
            "decision_model": self.decision_model.to_dict(),
            "triggers": [t.to_dict() for t in self.triggers],
            "forbidden_actions": self.forbidden_actions,
            "stress_response": self.stress_response.to_dict(),
            "mistake_patterns": self.mistake_patterns,
            "growth_rules": self.growth_rules.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterBehavior":
        return cls(
            character_id=d.get("character_id", ""),
            professional_identity=d.get("professional_identity", ""),
            speech_pattern=SpeechPattern.from_dict(d.get("speech_pattern", {})),
            decision_model=BehavioralDecisionModel.from_dict(d.get("decision_model", {})),
            triggers=[Trigger.from_dict(t) for t in d.get("triggers", [])],
            forbidden_actions=d.get("forbidden_actions", []),
            stress_response=StressResponse.from_dict(d.get("stress_response", {})),
            mistake_patterns=d.get("mistake_patterns", []),
            growth_rules=GrowthRules.from_dict(d.get("growth_rules", {})),
        )

    @classmethod
    def infer_from_character(cls, character) -> "CharacterBehavior":
        """Generate initial CharacterBehavior from an existing Character."""
        s = character.static if hasattr(character, 'static') else character
        behavior = cls(character_id=getattr(character, 'id', '') or s.name)

        identity = getattr(s, 'identity', '')
        personality = getattr(s, 'personality', '')
        speech_style = getattr(s, 'speech_style', '')

        # --- Layer 1: Who (professional identity) ---
        if "法医" in identity:
            behavior.professional_identity = "法医"
        elif "刑警" in identity or "警察" in identity or "队长" in identity:
            behavior.professional_identity = "刑警"
        elif "画家" in identity or "画廊" in identity:
            behavior.professional_identity = "画家"

        # --- Layer 4: Speak (language style, lowest priority) ---
        is_concise = "短" in speech_style or "简洁" in speech_style
        is_crude = "粗" in speech_style or "脏" in speech_style
        is_emotional = "感性" in personality or "冲动" in personality
        uses_metaphor = "比喻" in speech_style or "诗意" in speech_style

        behavior.speech_pattern = SpeechPattern(
            avg_sentence_length=8 if is_concise else 12,
            curse_probability=0.3 if is_crude else 0.0,
            explain_reasoning="理性" not in personality and "冷静" not in personality,
            metaphor_frequency=0.3 if uses_metaphor else 0.2,  # default 20%, not 100%
            emotional_words="high" if is_emotional else "medium",
            professional_terminology_first=True,  # default: profession over style
        )

        # --- Layer 3: Act (decision priorities) ---
        dm = BehavioralDecisionModel()
        if "勇敢" in personality:
            dm.priority.append("courage")
        if "忠诚" in personality:
            dm.priority.append("loyalty")
        if "正直" in personality:
            dm.priority.append("truth")
        dm.priority.extend(["friends", "emotion", "safety"])
        dm.decision_speed = "impulsive" if "冲动" in personality else "moderate"
        dm.risk_tolerance = "high" if "勇敢" in personality or "冒险" in personality else "moderate"
        behavior.decision_model = dm

        # --- Trigger: escalation-based, not single-response ---
        flaws = getattr(s, 'flaws', '')
        if "愤怒" in flaws or "暴躁" in personality:
            behavior.triggers.append(Trigger(
                condition="被挑衅",
                behavior_tendency="克制",
                escalation_steps=["克制", "警告", "愤怒反击"],
                intensity=8,
            ))
        if "不信任" in flaws or "多疑" in personality:
            behavior.triggers.append(Trigger(
                condition="被欺骗",
                behavior_tendency="保持戒心",
                escalation_steps=["保持戒心", "暗中调查", "彻底切断信任"],
                intensity=9,
            ))

        # --- Forbidden actions ---
        if "主角" in identity or "正" in personality:
            behavior.forbidden_actions.append("背叛同伴")

        # --- Stress response ---
        if "冲动" in flaws:
            behavior.stress_response = StressResponse(
                threshold=6, behavioral_distortion="决策速度加快但判断力下降", regression_target="情绪化决策"
            )

        goals = getattr(s, 'goals', '')
        behavior.growth_rules = GrowthRules(positive_growth_direction=goals, learning_rate=0.3)
        return behavior

    def to_prompt(self) -> str:
        """
        Generate behavior constraints with Who→Want→Act→Speak layer priority.

        The model is instructed to prioritize:
        Layer 1 (Who): Professional identity — what the character IS
        Layer 2 (Want): Scene goals — what the character NEEDS right now
        Layer 3 (Act): Decision & trigger rules — how the character CHOOSES
        Layer 4 (Speak): Language style — how the character EXPRESSES (lowest priority)

        ~200-400 tokens, compact injection for WriterAgent.
        """
        lines = []

        # --- Header with priority instruction ---
        lines.append("[行为约束 — 身份>目标>行为>语言,优先级从高到低]")

        # --- Layer 1: Who (Professional Identity) ---
        if self.professional_identity:
            identity_rules = {
                "法医": "你是法医,所有结论必须基于证据,优先使用专业术语描述。文学化表达仅作极偶尔的补充,不能替代专业判断。",
                "刑警": "你是刑警,说话简洁直接,以获取信息和推进调查为第一目标。不废话,不铺垫。",
                "画家": "你是画家,对视觉和色彩敏感。但面对质询时,保护自己比展示艺术人格更重要。",
            }
            lines.append(f"身份: {self.professional_identity}")
            if self.professional_identity in identity_rules:
                lines.append(f"身份规则: {identity_rules[self.professional_identity]}")

        # --- Layer 2: Want (Scene Goals & Priorities) ---
        dm = self.decision_model
        if dm.scene_priorities:
            lines.append(f"目标: 当前场景中{' > '.join(dm.scene_priorities)}(前面远优先于后面)")

        # --- Layer 3: Act (Decision Rules & Triggers) ---
        # Decision model
        decision = dm.to_prompt()
        if decision:
            lines.append(f"决策: {decision}")

        # Triggers with escalation (critical: show ladder, not single response)
        if self.triggers:
            trigger_strs = []
            for t in self.triggers[:3]:
                if t.escalation_steps:
                    ladder = " → ".join(t.escalation_steps)
                    trigger_strs.append(f"当{t.condition}时: {ladder}(逐步升级,不要跳级)")
                else:
                    trigger_strs.append(f"当{t.condition}时→{t.behavior_tendency}")
            lines.append(f"触发升级链: {'; '.join(trigger_strs)}")

        # Forbidden actions
        if self.forbidden_actions:
            lines.append(f"红线(绝不): {'; '.join(self.forbidden_actions)}")

        # Stress response
        stress = self.stress_response.to_prompt()
        if stress:
            lines.append(f"压力: {stress}")

        # --- Layer 4: Speak (Language Style — LOWEST priority) ---
        speech = self.speech_pattern.to_prompt()
        if speech:
            lines.append(f"语言: {speech}")

        # --- Optional: Growth & mistakes ---
        if self.mistake_patterns:
            lines.append(f"常见失误: {', '.join(self.mistake_patterns)}")
        growth = self.growth_rules.to_prompt()
        if growth:
            lines.append(f"成长: {growth}")

        return "\n".join(f"  {l}" for l in lines)

    def react_to_situation(self, situation: str) -> str:
        """Rule-based behavioral tendency for a given situation description."""
        for trigger in self.triggers:
            if trigger.condition in situation:
                return trigger.behavior_tendency
        return "根据当前信息正常应对"

    def would_say(self, text: str) -> bool:
        """Quick heuristic check: does dialogue roughly match speech_pattern?"""
        char_count = len(text)
        rules = self.speech_pattern
        if rules.avg_sentence_length:
            if char_count < rules.avg_sentence_length * 0.3:
                return False
            if char_count > rules.avg_sentence_length * 5:
                return False
        if not rules.explain_reasoning and ("因为" in text or "所以" in text):
            return False
        return True


# ============================================================
# Behavior Manager
# ============================================================

class BehaviorManager:
    """Manages CharacterBehavior instances with optional SQLite persistence."""

    def __init__(self, db=None):
        self._db = db
        self._cache: Dict[str, CharacterBehavior] = {}

    def get(self, character_id: str) -> Optional[CharacterBehavior]:
        if character_id in self._cache:
            return self._cache[character_id]
        if self._db:
            row = self._db.get_character_behavior(character_id)
            if row:
                behavior = CharacterBehavior.from_dict(row)
                self._cache[character_id] = behavior
                return behavior
        return None

    def get_or_infer(self, character) -> CharacterBehavior:
        if isinstance(character, str):
            char_id = character
            char_name = character
        else:
            char_id = getattr(character, 'id', '') or character.static.name
            char_name = char_id
        existing = self.get(char_id)
        if existing:
            return existing
        if isinstance(character, str):
            behavior = CharacterBehavior(character_id=char_id)
        else:
            behavior = CharacterBehavior.infer_from_character(character)
        self._cache[char_id] = behavior
        return behavior

    def save(self, behavior: CharacterBehavior) -> None:
        self._cache[behavior.character_id] = behavior
        if self._db:
            self._db.upsert_character_behavior(behavior.to_dict())

    def save_all(self, behaviors: List[CharacterBehavior]) -> None:
        for b in behaviors:
            self.save(b)
