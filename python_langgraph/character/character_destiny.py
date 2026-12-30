"""
CharacterDestinyPlanner — V3.1 角色命运规划器.
Gives S/A-tier characters independent destiny lines with fork points and endings.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


DESTINY_PATTERNS: Dict[str, Dict[str, Any]] = {
    "hero_destiny": {
        "label": "英雄天命",
        "endings": ["拯救世界后退隐", "牺牲自己封印邪恶", "建立新秩序", "流浪四方"],
        "fork_triggers": ["重大背叛", "导师之死", "至爱遇险", "发现真相"],
    },
    "villain_destiny": {
        "label": "枭雄之路",
        "endings": ["登顶后众叛亲离", "幡然悔悟", "与主角同归于尽", "被手下背叛"],
        "fork_triggers": ["棋逢对手", "计划出现变数", "情感软肋暴露"],
    },
    "mentor_destiny": {
        "label": "传承使命",
        "endings": ["为弟子牺牲", "功成身退", "走火入魔", "寿终正寝"],
        "fork_triggers": ["弟子超越自己", "旧敌寻仇", "秘密被揭开"],
    },
    "rival_destiny": {
        "label": "宿命对决",
        "endings": ["惺惺相惜联手", "最终一战一死一伤", "放下执念和解", "两败俱伤"],
        "fork_triggers": ["共同敌人出现", "理念冲突爆发", "意外并肩作战"],
    },
    "independent_destiny": {
        "label": "独行之道",
        "endings": ["独自成就大业", "找到归宿隐退", "为理想献身", "远走他乡"],
        "fork_triggers": ["遇到羁绊", "理想破灭", "发现新的追求"],
    },
    "support_destiny": {
        "label": "辅佐之路",
        "endings": ["成为一方之主", "为守护之人牺牲", "功成身退", "自立门户"],
        "fork_triggers": ["守护之人遇险", "自己的野心觉醒", "被迫做出选择"],
    },
}

ARC_TO_DESTINY = {
    "hero_journey": "hero_destiny", "corruption": "villain_destiny",
    "mentor": "mentor_destiny", "tragedy": "independent_destiny",
    "redemption": "hero_destiny",
}

TIER_INDEPENDENCE = {"S": 0.95, "A": 0.85, "B": 0.6, "C": 0.3}


@dataclass
class ForkPoint:
    chapter: int; description: str
    choices: List[str] = field(default_factory=list)
    chosen_path: str = ""; consequence: str = ""
    def to_dict(self) -> dict:
        return {"chapter": self.chapter, "description": self.description,
                "choices": self.choices, "chosen_path": self.chosen_path,
                "consequence": self.consequence}
    @classmethod
    def from_dict(cls, d: dict) -> "ForkPoint":
        return cls(d.get("chapter",0), d.get("description",""),
                   d.get("choices",[]), d.get("chosen_path",""),
                   d.get("consequence",""))


@dataclass
class CharacterDestiny:
    character_id: str; character_name: str = ""
    destiny_type: str = "independent_destiny"
    destiny_goal: str = ""; current_path: str = ""
    possible_endings: List[str] = field(default_factory=list)
    fork_points: List[ForkPoint] = field(default_factory=list)
    independence_score: float = 0.5

    @property
    def destiny_label(self) -> str:
        return DESTINY_PATTERNS.get(self.destiny_type, {}).get("label", self.destiny_type)

    def record_fork(self, chapter: int, desc: str, choices: List[str], chosen: str = "", consequence: str = ""):
        self.fork_points.append(ForkPoint(chapter, desc, choices, chosen, consequence))

    def get_ending_probs(self) -> Dict[str, float]:
        if not self.possible_endings: return {}
        base = 1.0 / len(self.possible_endings)
        probs = {e: base for e in self.possible_endings}
        for fp in self.fork_points:
            if fp.chosen_path:
                for e in self.possible_endings:
                    if any(kw in fp.chosen_path for kw in e[:3]): probs[e] += 0.1
        total = sum(probs.values())
        return {k: v / total for k, v in probs.items()} if total > 0 else probs

    def to_dict(self) -> dict:
        return {"character_id":self.character_id,"character_name":self.character_name,
                "destiny_type":self.destiny_type,"destiny_goal":self.destiny_goal,
                "current_path":self.current_path,"possible_endings":self.possible_endings,
                "fork_points":[fp.to_dict() for fp in self.fork_points],
                "independence_score":self.independence_score}
    @classmethod
    def from_dict(cls, d: dict) -> "CharacterDestiny":
        return cls(d.get("character_id",""), d.get("character_name",""),
                   d.get("destiny_type","independent_destiny"),
                   d.get("destiny_goal",""), d.get("current_path",""),
                   d.get("possible_endings",[]),
                   [ForkPoint.from_dict(fp) for fp in d.get("fork_points",[])],
                   d.get("independence_score",0.5))


class CharacterDestinyPlanner:
    """Plans independent destiny lines for characters."""

    def __init__(self, llm_fn=None):
        self.llm_fn = llm_fn
        self._destinies: Dict[str, CharacterDestiny] = {}

    def create_destiny(self, cid: str, tier: str = "B", name: str = "",
                       arc_type: str = "", profile: Optional[Any] = None) -> CharacterDestiny:
        dtype = ARC_TO_DESTINY.get(arc_type, "independent_destiny")
        pat = DESTINY_PATTERNS.get(dtype, DESTINY_PATTERNS["independent_destiny"])
        endings = list(pat["endings"])
        ind = TIER_INDEPENDENCE.get(tier, 0.2)
        d = CharacterDestiny(cid, name, dtype, endings[0] if endings else "找到归宿",
                            "toward_goal", endings, [], ind)
        self._destinies[cid] = d
        return d

    def get_destiny(self, cid: str) -> Optional[CharacterDestiny]:
        return self._destinies.get(cid)

    def get_or_create_destiny(self, cid: str, tier: str = "B", name: str = "",
                              arc_type: str = "") -> CharacterDestiny:
        return self._destinies.get(cid) or self.create_destiny(cid, tier, name, arc_type)

    def evaluate_fork(self, cid: str, chapter: int, events: List[dict],
                      story_state: Optional[dict] = None) -> Optional[Dict[str, Any]]:
        d = self._destinies.get(cid)
        if not d: return None
        pat = DESTINY_PATTERNS.get(d.destiny_type, {})
        triggers = pat.get("fork_triggers", [])
        for ev in events:
            desc = ev.get("description", ev.get("summary", ""))
            for t in triggers:
                if t in desc:
                    return {"at_fork": True, "character_id": cid, "trigger": t,
                            "event": desc, "possible_paths": d.possible_endings[:3],
                            "independence_score": d.independence_score}
        return None

    def get_independent_plot(self, cid: str) -> List[Dict[str, Any]]:
        d = self._destinies.get(cid)
        if not d or d.independence_score < 0.5: return []
        suggestions = []
        if d.independence_score >= 0.8:
            suggestions.append({"type":"independent_chapter",
                "description":f"建议给 {d.character_name} 安排独立POV章节",
                "focus":d.destiny_goal,"independence":d.independence_score})
        if d.independence_score >= 0.6:
            suggestions.append({"type":"subplot",
                "description":f"建议发展 {d.character_name} 的副线: {d.destiny_goal}",
                "direction":d.possible_endings[0] if d.possible_endings else "",
                "independence":d.independence_score})
        return suggestions

    def generate_ending_scenario(self, cid: str, idx: int = 0) -> Optional[str]:
        d = self._destinies.get(cid)
        if not d or not d.possible_endings: return None
        idx = min(idx, len(d.possible_endings) - 1)
        ending = d.possible_endings[idx]
        label = DESTINY_PATTERNS.get(d.destiny_type, {}).get("label", d.destiny_type)
        return f"{d.character_name}的{label}结局: {ending}"

    def get_destiny_summary(self) -> List[Dict[str, Any]]:
        return [{"character_id":cid,"character_name":d.character_name,
                 "destiny_type":d.destiny_label,"goal":d.destiny_goal,
                 "possible_endings":d.possible_endings,
                 "independence":d.independence_score,"forks":len(d.fork_points)}
                for cid, d in self._destinies.items()]

    def to_dict(self) -> dict:
        return {cid: d.to_dict() for cid, d in self._destinies.items()}

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterDestinyPlanner":
        planner = cls()
        for cid, dd in d.items():
            planner._destinies[cid] = CharacterDestiny.from_dict(dd)
        return planner
