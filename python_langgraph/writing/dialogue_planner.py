"""
DialoguePlanner — V3.0 对话规划器.
Inserts between SceneDirector and WriterAgent, constraining WriterAgent
to translate structured beats into text only.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


VOICE_TEMPLATES: Dict[str, str] = {
    "洒脱": "直接豪爽，短句为主，语气轻松，不喜拐弯抹角",
    "聪慧": "用词精准，逻辑清晰，善用比喻，点到即止",
    "阴狠": "话中有话，语气阴冷，常用反问和暗示",
    "威严": "用词正式，语气沉稳，指令简短明确",
    "机灵": "语速快，善用俏皮话，察言观色",
    "粗犷": "大嗓门，直来直去，不拘小节",
    "文雅": "措辞考究，引经据典，语气温和",
    "沉默": "言简意赅，寡言但有力",
    "热情": "带笑意，语气温暖，话语亲切",
    "冷漠": "话少且冷，语速慢，毫无波澜",
}


@dataclass
class DialogueBeat:
    """A single dialogue beat."""
    order: int; speaker: str; listener: str = ""
    intent: str = ""; emotion: str = ""; subtext: str = ""
    information_to_reveal: str = ""; character_voice: str = ""

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}

    @classmethod
    def from_dict(cls, d: dict) -> "DialogueBeat":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class DialoguePlan:
    """Complete dialogue plan for a scene."""
    scene_id: str; participants: List[str] = field(default_factory=list)
    beats: List[DialogueBeat] = field(default_factory=list)
    power_dynamics: str = ""; emotional_arc: str = ""

    def to_dict(self) -> dict:
        return {"scene_id": self.scene_id, "participants": self.participants,
                "beats": [b.to_dict() for b in self.beats],
                "power_dynamics": self.power_dynamics, "emotional_arc": self.emotional_arc}


class DialoguePlanner:
    """Plans dialogue beats from scene plans, constraining WriterAgent."""

    INTENTS = ["隐瞒", "揭露", "试探", "威胁", "安抚", "挑衅", "劝说", "告别", "表白", "嘲讽", "质问", "敷衍", "暗示", "拒绝", "承诺"]

    def __init__(self, llm_fn=None):
        self.llm_fn = llm_fn
        self._voices: Dict[str, str] = {}

    def plan_with_goals(self, scenes: list, chars: list = None) -> list:
        """V6: Plan dialogues with ConversationGoal for multi-layer depth."""
        plans = self.plan_dialogues(scenes, chars)
        for plan in plans:
            for beat in plan.beats:
                cg = ConversationGoal(speaker=beat.speaker, listener=beat.listener,
                                      surface_goal=beat.intent,
                                      real_goal=beat.subtext or beat.intent,
                                      subtext=beat.subtext or "")
                beat.subtext = cg.to_prompt()
        return plans

    def register_character_voice(self, cid: str, personality: str = "", speech: str = ""):
        voice = speech
        if not voice and personality:
            for kw, tmpl in VOICE_TEMPLATES.items():
                if kw in personality: voice = tmpl; break
        if voice: self._voices[cid] = voice

    def get_character_voice(self, cid: str) -> str:
        return self._voices.get(cid, "")

    def plan_dialogues(self, scenes: List[dict],
                       characters: Optional[List[dict]] = None,
                       relationships: Optional[List[dict]] = None) -> List[DialoguePlan]:
        plans = []
        for i, scene in enumerate(scenes):
            plan = self._plan_scene_dialogue(scene, i, characters, relationships)
            if plan and plan.beats: plans.append(plan)
        return plans

    def _plan_scene_dialogue(self, scene: dict, idx: int,
                             chars: Optional[List[dict]],
                             rels: Optional[List[dict]]) -> Optional[DialoguePlan]:
        scene_chars = scene.get("characters", scene.get("character_focus", []))
        if isinstance(scene_chars, str): scene_chars = [scene_chars]
        if len(scene_chars) < 2: return None

        beats_data = scene.get("beats", [])
        if not beats_data: return None

        participants = list(scene_chars)[:4]
        plan = DialoguePlan(scene_id=f"scene_{idx + 1}", participants=participants,
                           power_dynamics=self._infer_power(participants, rels),
                           emotional_arc=self._infer_arc(scene))

        order = 0
        for bd in beats_data:
            if not isinstance(bd, dict): continue
            bt = bd.get("beat_type", bd.get("type", ""))
            desc = bd.get("description", bd.get("desc", ""))
            if bt in ("pressure", "escalation", "climax"):
                sp, li = self._pick_speakers(participants, order)
                plan.beats.append(DialogueBeat(
                    order=order, speaker=sp, listener=li,
                    intent=self._pick_intent(bt, desc),
                    emotion=bd.get("target_emotion", ""),
                    subtext=self._gen_subtext(self._pick_intent(bt, desc), desc),
                    information_to_reveal=desc[:80],
                    character_voice=self.get_character_voice(sp)))
                order += 1
            elif bt in ("reveal", "relationship_shift"):
                for sp in participants:
                    li = [p for p in participants if p != sp][0] if len(participants) > 1 else ""
                    plan.beats.append(DialogueBeat(
                        order=order, speaker=sp, listener=li,
                        intent="揭露" if bt == "reveal" else "表白",
                        emotion=bd.get("target_emotion", ""),
                        subtext=self._gen_subtext("揭露", desc),
                        information_to_reveal=desc[:80],
                        character_voice=self.get_character_voice(sp)))
                    order += 1
        return plan if plan.beats else None

    def _pick_speakers(self, participants: List[str], order: int) -> tuple:
        sp = participants[order % len(participants)]
        others = [p for p in participants if p != sp]
        return (sp, others[0] if others else sp)

    def _pick_intent(self, beat_type: str, desc: str) -> str:
        m = {"pressure": "质问", "climax": "揭露", "escalation": "威胁"}
        base = m.get(beat_type, "试探")
        for kw in self.INTENTS:
            if kw in desc: return kw
        return base

    def _gen_subtext(self, intent: str, desc: str) -> str:
        m = {"隐瞒": "表面说无关的话，实际在回避核心问题",
             "揭露": "表面在陈述，实际在施压或测试反应",
             "试探": "表面在闲聊，实际在收集信息",
             "威胁": "表面客气，实际在划底线",
             "安抚": "表面在安慰，实际在争取时间",
             "挑衅": "表面在质疑，实际在激怒对方",
             "表白": "表面在陈述，实际在暴露内心"}
        return m.get(intent, desc[:60])

    def _infer_power(self, participants: List[str], rels: Optional[List[dict]]) -> str:
        if not rels: return "equal"
        for r in rels:
            if isinstance(r, dict):
                h = float(r.get("hostility", r.get("dimensions", {}).get("hostility", 0)) or 0)
                if h > 6.0: return "negotiating"
        return "equal"

    def _infer_arc(self, scene: dict) -> str:
        ems = [b.get("target_emotion","") for b in scene.get("beats",[]) if isinstance(b, dict) and b.get("target_emotion")]
        return f"{ems[0]}→{ems[-1]}" if len(ems) >= 2 else ""

    def to_writer_prompt(self, plans: List[DialoguePlan]) -> str:
        if not plans: return ""
        lines = ["【对话指令 — 严格按照以下节拍写作对话】", ""]
        for plan in plans:
            lines.append(f"## {plan.scene_id}")
            if plan.power_dynamics: lines.append(f"权力: {plan.power_dynamics}")
            if plan.emotional_arc: lines.append(f"情感弧线: {plan.emotional_arc}")
            lines.append("节拍:")
            for b in plan.beats:
                lines.append(f"  [{b.order}] {b.speaker}→{b.listener} | {b.intent} | {b.emotion}")
                if b.subtext: lines.append(f"      潜台词: {b.subtext}")
                if b.character_voice: lines.append(f"      语音: {b.character_voice[:60]}")
            lines.append("")
        lines.append("【重要】只展开以上节拍为自然对白，不得更改意图/情绪/潜台词。")
        return "\n".join(lines)

    @staticmethod
    def validate_ooc(text: str, profile: Any) -> bool:
        if not text or not profile: return True
        pers = (getattr(profile, 'personality', '') or '')
        if '沉默' in pers and len(text) > 200: return False
        if '文雅' in pers and any(w in text for w in ['我操','妈的','滚']): return False
        return True


@dataclass
class ConversationGoal:
    """V4.0: Multi-layer dialogue — surface vs real vs subtext."""
    speaker: str; listener: str = ""
    surface_goal: str = ""; real_goal: str = ""; subtext: str = ""
    power_dynamic: str = "equal"
    def to_prompt(self) -> str:
        return f"{self.speaker}→{self.listener}: 表层({self.surface_goal}) 真实({self.real_goal}) 潜({self.subtext})"
