"""
CharacterMind — V5.0 统一角色心智.
Unifies Brain+Goal+Relation+Memory+Behavior. Decision: Belief→Goal→Intent→Action.
"""

from typing import Dict, List, Any
from dataclasses import dataclass, field


@dataclass
class CharacterMind:
    character_id: str; name: str = ""
    beliefs: List[str] = field(default_factory=list)
    goals: List[dict] = field(default_factory=list)
    memories: List[str] = field(default_factory=list)
    relationships: List[dict] = field(default_factory=list)
    traits: Dict[str, float] = field(default_factory=dict)
    emotional_state: str = "neutral"; tension_level: float = 50.0

    def decide(self, situation: str) -> dict:
        intent = self._derive_intent(situation)
        actions = {"观察":"评估局势","收集":"收集信息","推进":"前往目标",
                   "战斗":"准备战斗","对话":"与关键人物对话"}
        action = next((v for k,v in actions.items() if k in intent), "评估局势")
        return {"character":self.name,"intent":intent,"action":action,
                "emotion":self.emotional_state,
                "beliefs": [b for b in self.beliefs if any(kw in situation for kw in b[:2])]}

    def _derive_intent(self, situation: str) -> str:
        for g in self.goals:
            if g.get("title","") and any(kw in situation for kw in g.get("title","")[:3]):
                return g.get("title","")
        return "收集信息"

    def react(self, event: dict) -> dict:
        t = event.get("event_type","")
        if t == "trauma_event": self.tension_level = min(100, self.tension_level + 20); return {"emotion":"shocked","delta":20}
        if t == "growth_milestone": self.tension_level = max(0, self.tension_level - 10); return {"emotion":"determined","delta":-10}
        return {"emotion":self.emotional_state,"delta":0}

    def snapshot(self) -> str:
        lines = [f"【{self.name}】"]
        if self.beliefs: lines.append(f"  信念: {', '.join(self.beliefs[:3])}")
        if self.goals: lines.append(f"  目标: {', '.join(g.get('title','') for g in self.goals[:3])}")
        if self.relationships: lines.append(f"  关系: {', '.join(r.get('name','')+'='+r.get('stage','') for r in self.relationships[:3])}")
        if self.emotional_state != "neutral": lines.append(f"  情绪: {self.emotional_state}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {k:v for k,v in self.__dict__.items()}
    @classmethod
    def from_dict(cls, d: dict) -> "CharacterMind":
        return cls(**{k:v for k,v in d.items() if k in cls.__dataclass_fields__})


# V6.0: LongTermPlan — autonomous multi-chapter plan
@dataclass
class LongTermPlan:
    goal: str; stages: List[dict] = field(default_factory=list)
    current_stage: int = 0; progress: float = 0.0; independence: float = 0.5

    def advance(self, chapter: int) -> dict:
        if self.current_stage < len(self.stages):
            stage = self.stages[self.current_stage]
            stage["completed"] = True; self.current_stage += 1
            self.progress = self.current_stage / max(1, len(self.stages))
            return {"stage": stage.get("name",""), "completed": True, "next": self._next_stage()}
        return {"completed": True, "msg": "plan finished"}

    def _next_stage(self) -> str:
        if self.current_stage < len(self.stages):
            return self.stages[self.current_stage].get("name", "")
        return ""

    def autonomous_tick(self, chapter: int, character_appearing: bool) -> dict:
        """Even if character doesn't appear, advance the plan."""
        if not character_appearing and self.independence > 0.6:
            return {"auto_advance": True, "progress": self.progress}
        return {"auto_advance": False}

    def to_dict(self) -> dict: return self.__dict__
    @classmethod
    def from_dict(cls, d: dict) -> "LongTermPlan":
        return cls(**{k:v for k,v in d.items() if k in cls.__dataclass_fields__})
