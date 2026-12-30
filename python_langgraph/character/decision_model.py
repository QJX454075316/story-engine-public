"""
DecisionModel (决策层) — V3.2 Layer 2: Intent → Action.

Layer 1 (DeepCharacterBrain): 分析 → CharacterIntent
Layer 2 (DecisionModel 本层): Intent → StructuredDecision
Layer 3 (BehaviorGenerator): Action → 文本表现

Input: CharacterIntent + CharacterProfile + goals + conflicts
Output: StructuredDecision {action, dialogue_intent, emotion_shifts, conflict_stance}
"""

import asyncio
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from .character_profile import CharacterProfile


@dataclass
class Decision:
    character_name: str
    action: str
    dialogue_intent: str = ""
    dialogue_text: str = ""
    emotion_shifts: Dict[str, float] = field(default_factory=dict)
    goal_progress: Optional[Dict[str, float]] = None
    reasoning: str = ""
    conflict_stance: str = ""


class DecisionModel:
    """
    Character decision engine.
    Evaluates available actions against the character's personality,
    goals, conflicts, and behavioral constraints.
    """

    def __init__(self, llm_fn=None, async_llm_fn=None):
        self.llm_fn = llm_fn
        self.async_llm_fn = async_llm_fn

    def decide(self, character: CharacterProfile,
               situation: str,
               goals: Optional[List[dict]] = None,
               conflicts: Optional[List[dict]] = None,
               context: Optional[dict] = None) -> Decision:
        """Decide what a character does next in the given situation."""
        if self.llm_fn:
            return self._decide_with_llm(character, situation, goals, conflicts, context)
        return self._decide_rule_based(character, situation, goals, conflicts, context)

    def decide_all(self, characters: List[CharacterProfile],
                   situation: str,
                   context: Optional[dict] = None) -> List[Decision]:
        """Decide actions for all characters present in a scene."""
        return [self.decide(c, situation, context=context) for c in characters]

    async def adecide(
        self,
        character: CharacterProfile,
        situation: str,
        goals: Optional[List[dict]] = None,
        conflicts: Optional[List[dict]] = None,
        context: Optional[dict] = None,
    ) -> Decision:
        if self.async_llm_fn:
            return await self._adecide_with_llm(
                character, situation, goals, conflicts, context
            )
        if self.llm_fn:
            return await asyncio.to_thread(
                self._decide_with_llm,
                character, situation, goals, conflicts, context,
            )
        return self._decide_rule_based(character, situation, goals, conflicts, context)

    async def adecide_all(
        self,
        characters: List[CharacterProfile],
        situation: str,
        context: Optional[dict] = None,
    ) -> List[Decision]:
        return list(await asyncio.gather(*(
            self.adecide(character, situation, context=context)
            for character in characters
        )))

    def to_prompt(self, decision: Decision) -> str:
        """Convert a single decision into a Writer instruction line."""
        lines = [f"[{decision.character_name}] 决策: {decision.action}"]
        if decision.dialogue_intent:
            lines.append(f"  台词意图: {decision.dialogue_intent}")
        if decision.dialogue_text:
            lines.append(f"  建议台词: {decision.dialogue_text}")
        if decision.emotion_shifts:
            shifts = ", ".join(f"{k}:{v:+.1f}" for k, v in decision.emotion_shifts.items())
            lines.append(f"  情绪变化: {shifts}")
        if decision.conflict_stance:
            lines.append(f"  冲突姿态: {decision.conflict_stance}")
        if decision.reasoning:
            lines.append(f"  原因: {decision.reasoning}")
        return "\n".join(lines)

    def to_prompt_block(self, decisions: List[Decision]) -> str:
        """Generate a Writer prompt block from all character decisions."""
        if not decisions:
            return ""
        lines = ["【角色决策 — 写作时必须严格执行】"]
        for d in decisions:
            lines.append(self.to_prompt(d))
            lines.append("")
        return "\n".join(lines)

    # ================================================================
    # Internal
    # ================================================================

    async def _adecide_with_llm(
        self,
        character: CharacterProfile,
        situation: str,
        goals: Optional[List[dict]],
        conflicts: Optional[List[dict]],
        context: Optional[dict],
    ) -> Decision:
        system, user = self._build_llm_request(
            character, situation, goals, conflicts, context
        )
        try:
            response = await self.async_llm_fn(system, user)
            decision = self._parse_llm_decision(character, response)
            if decision:
                return decision
        except Exception:
            pass
        return self._decide_rule_based(character, situation, goals, conflicts, context)

    def _decide_with_llm(self, character: CharacterProfile,
                         situation: str,
                         goals: Optional[List[dict]],
                         conflicts: Optional[List[dict]],
                         context: Optional[dict]) -> Decision:
        system, user = self._build_llm_request(
            character, situation, goals, conflicts, context
        )
        try:
            response = self.llm_fn(system, user)
            decision = self._parse_llm_decision(character, response)
            if decision:
                return decision
        except Exception:
            pass
        return self._decide_rule_based(character, situation, goals, conflicts, context)

    def _build_llm_request(
        self,
        character: CharacterProfile,
        situation: str,
        goals: Optional[List[dict]],
        conflicts: Optional[List[dict]],
        context: Optional[dict],
    ) -> tuple[str, str]:
        system = ("你是角色决策引擎。基于角色的完整人格（价值观、恐惧、欲望、弱点、习惯），"
                  "判断角色在当前情境下会采取什么行动。严格遵循角色人格，不得违背。")

        goals_text = ""
        if goals:
            goals_text = "目标:\n" + "\n".join(
                f"- [{g.get('priority','?')}] {g.get('title','')}" for g in goals
            )

        conflicts_text = ""
        if conflicts:
            conflicts_text = "冲突:\n" + "\n".join(
                f"- {c.get('title','')} [升级:{c.get('escalation_level',0)}]" for c in conflicts
            )

        ctx_text = ""
        if context:
            ctx_text = f"场景环境: {context.get('location','')}\n"
            others = context.get("other_characters", [])
            if others:
                ctx_text += f"在场角色: {', '.join(others)}"

        user = f"""{character.to_prompt()}

【当前情境】
{situation}

{ctx_text}
{goals_text}
{conflicts_text}

请决定这个角色会怎么做。返回严格JSON：
{{"action": "具体行动", "dialogue_intent": "台词想表达什么",
"dialogue_text": "建议台词", "emotion_shifts": {{"情绪": 变化值}},
"conflict_stance": "confront/avoid/manipulate/observe",
"reasoning": "为什么这样做（结合价值观/恐惧/欲望/弱点）"}}"""
        return system, user

    @staticmethod
    def _parse_llm_decision(character: CharacterProfile, response: str) -> Optional[Decision]:
        try:
            from ..core.json_utils import extract_json
            data = extract_json(response)
            if isinstance(data, dict):
                return Decision(
                    character_name=character.name,
                    action=data.get("action", "观察局势"),
                    dialogue_intent=data.get("dialogue_intent", ""),
                    dialogue_text=data.get("dialogue_text", ""),
                    emotion_shifts=data.get("emotion_shifts", {}),
                    conflict_stance=data.get("conflict_stance", "observe"),
                    reasoning=data.get("reasoning", ""),
                )
        except Exception:
            pass
        return None

    def _decide_rule_based(self, character: CharacterProfile,
                           situation: str,
                           goals: Optional[List[dict]],
                           conflicts: Optional[List[dict]],
                           context: Optional[dict]) -> Decision:
        tendency = character.get_conflict_tendency()

        action_map = {
            "confront": "直接面对问题，尝试通过行动改变局面",
            "avoid": "避开正面冲突，寻找迂回路线",
            "manipulate": "通过言语或行动诱导他人按自己的意愿行事",
            "observe": "保持观察，收集更多信息再做行动",
            "compromise": "寻求折中方案，避免局面继续恶化",
        }

        emotion = {}
        if "危险" in situation or "危机" in situation or "danger" in situation.lower():
            if tendency in ("confront", "observe"):
                emotion["警觉"] = 1.0
            else:
                emotion["紧张"] = 1.0

        return Decision(
            character_name=character.name,
            action=action_map.get(tendency, action_map["observe"]),
            dialogue_intent="表达角色的当前立场",
            dialogue_text="",
            emotion_shifts=emotion,
            conflict_stance=tendency,
            reasoning=f"基于人格倾向 '{tendency}' 的选择",
        )


