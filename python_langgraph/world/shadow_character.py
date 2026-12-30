"""
ShadowCharacterSystem — V3.0 影子角色系统.
Turns 20% of NPCs into "shadow characters" with hidden identities.
Enables foreshadowing recovery and world depth.
"""

import uuid
import random
from datetime import datetime
from typing import Dict, List, Optional, Any


def _uid(prefix: str = "shadow") -> str:
    return f"{prefix}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"


# ============================================================
# Shadow identity templates
# ============================================================

SHADOW_IDENTITIES: Dict[str, List[Dict[str, Any]]] = {
    "店小二": [
        {"identity": "退隐杀手", "hooks": ["手上老茧位置不对", "对血腥味异常警觉", "深夜独自练功"], "importance": 0.5},
        {"identity": "情报贩子", "hooks": ["总能第一时间知道消息", "暗中观察进出客人", "与人交换神秘纸条"], "importance": 0.4},
        {"identity": "前朝遗孤", "hooks": ["腰间佩戴特殊玉佩", "谈吐间偶尔流露贵族气", "被人暗中保护"], "importance": 0.6},
    ],
    "掌柜": [
        {"identity": "江湖退隐高手", "hooks": ["手下人对他异常恭敬", "谈及往事时忽然沉默", "账本中夹着旧伤药方"], "importance": 0.6},
        {"identity": "地下钱庄代理人", "hooks": ["账房从不让人进入", "深夜有人从后门送箱子", "和各方势力都有往来"], "importance": 0.5},
    ],
    "船夫": [
        {"identity": "前任帮主", "hooks": ["划桨手法暗合武学路数", "知晓河道上每一处暗桩", "手下人人对他毕恭毕敬"], "importance": 0.7},
        {"identity": "河道掌控者", "hooks": ["所有船夫都要他点头才能下河", "了解每一段水路的秘密", "与水匪有某种默契"], "importance": 0.5},
    ],
    "守卫": [
        {"identity": "卧底", "hooks": ["巡逻路线刻意留出死角", "看似迟钝实则暗中记录", "上报情报时总多一份副本"], "importance": 0.6},
        {"identity": "复仇者", "hooks": ["看某人时眼中闪过恨意", "搜集某人丢弃的东西", "深夜独自磨刀"], "importance": 0.5},
    ],
    "老樵夫": [
        {"identity": "隐世高人", "hooks": ["柴刀削铁如泥", "对武学随口点评皆中要害", "山间猛兽见了他绕道走"], "importance": 0.7},
        {"identity": "前朝老臣", "hooks": ["谈吐间引经据典", "对朝廷制度了如指掌", "藏着前朝的旧物件"], "importance": 0.6},
    ],
    "书生": [
        {"identity": "落难才子", "hooks": ["文章见识远超市井", "有意回避功名话题", "认得朝中要人的字迹"], "importance": 0.5},
        {"identity": "密探", "hooks": ["看似闲逛实则有意接近某人", "总能说出本不该知道的事", "笔迹与某组织暗号相似"], "importance": 0.6},
    ],
    "侠客": [
        {"identity": "隐居名宿", "hooks": ["举手投足间暗含大家风范", "被老江湖一眼认出", "腰间剑柄磨损处有宗门标记"], "importance": 0.6},
        {"identity": "背叛者", "hooks": ["不敢直视昔日同伴", "某些话题会让他骤然变色", "暗中传递情报给敌方"], "importance": 0.6},
    ],
    "药铺掌柜": [
        {"identity": "毒道高手", "hooks": ["对毒药药性了如指掌", "药柜深处藏着禁药", "治疗中毒者时手法异常熟练"], "importance": 0.5},
    ],
    "铁匠": [
        {"identity": "兵器大师", "hooks": ["打的铁器削铁如泥", "能一眼认出天下名兵", "锻造时有特殊手法暗含真气"], "importance": 0.6},
    ],
    "客栈老板娘": [
        {"identity": "退隐女侠", "hooks": ["手上功夫仍在", "某些老江湖对她格外尊敬", "墙上挂着一把保养极好的剑"], "importance": 0.6},
    ],
}

DEFAULT_SHADOW = [
    {"identity": "隐藏高手", "hooks": ["行为中有不经意的破绽", "人群中显得格格不入", "身怀绝技却不显露"], "importance": 0.3},
    {"identity": "带有秘密的人", "hooks": ["在不经意间流露异常", "对某些话题异常敏感", "深夜有人来寻"], "importance": 0.3},
]


class ForeshadowingEvent:
    """A planted foreshadowing hint."""
    def __init__(self, chapter: int, event_type: str, description: str, is_subtle: bool = True):
        self.chapter = chapter; self.event_type = event_type
        self.description = description; self.is_subtle = is_subtle

    def to_dict(self) -> dict:
        return {"chapter": self.chapter, "event_type": self.event_type,
                "description": self.description, "is_subtle": self.is_subtle}

    @classmethod
    def from_dict(cls, d: dict) -> "ForeshadowingEvent":
        return cls(d.get("chapter", 0), d.get("event_type", ""),
                   d.get("description", ""), d.get("is_subtle", True))


class ShadowCharacter:
    """A shadow character with hidden identity and future hooks."""

    def __init__(self, character_id: str, source_npc_id: str,
                 hidden_identity: str, hooks: List[str],
                 importance: float = 0.5,
                 reveal_start: int = 0, reveal_end: int = 0):
        self.character_id = character_id
        self.source_npc_id = source_npc_id
        self.hidden_identity = hidden_identity
        self.future_hooks = hooks
        self.importance_score = importance
        self.reveal_window = (reveal_start, reveal_end)
        self.foreshadowing_events: List[ForeshadowingEvent] = []
        self.is_revealed = False
        self.reveal_chapter = 0

    def plant_foreshadowing(self, chapter: int) -> Optional[ForeshadowingEvent]:
        used = len(self.foreshadowing_events)
        if used >= len(self.future_hooks):
            return None
        ev = ForeshadowingEvent(chapter, random.choice(["dialogue_hint", "behavior_anomaly", "appearance_detail"]),
                                self.future_hooks[used])
        self.foreshadowing_events.append(ev)
        return ev

    def check_reveal_ready(self, chapter: int) -> bool:
        if self.is_revealed or not self.reveal_window[0]:
            return False
        r0, r1 = self.reveal_window
        return r0 <= chapter <= (r1 or 9999)

    def reveal(self, chapter: int) -> dict:
        self.is_revealed = True; self.reveal_chapter = chapter
        return {"character_id": self.character_id, "hidden_identity": self.hidden_identity,
                "reveal_chapter": chapter, "hooks_used": len(self.foreshadowing_events)}

    def to_dict(self) -> dict:
        return {
            "character_id": self.character_id, "source_npc_id": self.source_npc_id,
            "hidden_identity": self.hidden_identity, "future_hooks": self.future_hooks,
            "importance_score": self.importance_score, "reveal_window": list(self.reveal_window),
            "foreshadowing_events": [e.to_dict() for e in self.foreshadowing_events],
            "is_revealed": self.is_revealed, "reveal_chapter": self.reveal_chapter,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ShadowCharacter":
        s = cls(d.get("character_id", ""), d.get("source_npc_id", ""),
                d.get("hidden_identity", ""), d.get("future_hooks", []),
                d.get("importance_score", 0.5),
                d.get("reveal_window", [0, 0])[0], d.get("reveal_window", [0, 0])[1])
        s.foreshadowing_events = [ForeshadowingEvent.from_dict(e) for e in d.get("foreshadowing_events", [])]
        s.is_revealed = d.get("is_revealed", False); s.reveal_chapter = d.get("reveal_chapter", 0)
        return s


class ShadowCharacterSystem:
    """Manages shadow character creation, foreshadowing, and revelation."""

    # F8: 默认关闭（原 0.20）——当前主线长度下 10-40 章揭示窗口基本必然
    # 烂尾（test11 58 孤儿根因之一）；SHADOW_CHARACTER_PROBABILITY 可开
    SHADOW_PROBABILITY = 0.0

    def __init__(self):
        self._shadows: Dict[str, ShadowCharacter] = {}

    def probability(self) -> float:
        import os
        raw = os.environ.get("SHADOW_CHARACTER_PROBABILITY", "")
        if str(raw).strip():
            try:
                return min(1.0, max(0.0, float(raw)))
            except (TypeError, ValueError):
                pass
        return self.SHADOW_PROBABILITY

    def should_be_shadow(self) -> bool:
        return random.random() < self.probability()

    def create_shadow(self, npc: Dict[str, Any],
                      reveal_start: int = 0, reveal_end: int = 0) -> Optional[ShadowCharacter]:
        role = npc.get("identity", npc.get("name", ""))
        templates = SHADOW_IDENTITIES.get(role, DEFAULT_SHADOW)
        tmpl = random.choice(templates)
        char_id = npc.get("id", npc.get("name", _uid("npc")))
        shadow = ShadowCharacter(char_id, char_id, tmpl["identity"],
                                 list(tmpl["hooks"]), tmpl["importance"],
                                 reveal_start, reveal_end)
        self._shadows[char_id] = shadow
        return shadow

    def get_shadow(self, cid: str) -> Optional[ShadowCharacter]:
        return self._shadows.get(cid)

    def get_dormant_shadows(self) -> List[ShadowCharacter]:
        return [s for s in self._shadows.values() if not s.is_revealed and s.foreshadowing_events]

    def get_ready_to_reveal(self, chapter: int) -> List[ShadowCharacter]:
        return [s for s in self._shadows.values() if s.check_reveal_ready(chapter)]

    def get_unrevealed_shadows(self) -> List[ShadowCharacter]:
        return [s for s in self._shadows.values() if not s.is_revealed]

    def plant_all_foreshadowing(self, chapter: int) -> List[ForeshadowingEvent]:
        events = []
        for s in self._shadows.values():
            if not s.is_revealed:
                ev = s.plant_foreshadowing(chapter)
                if ev: events.append(ev)
        return events

    def to_dict(self) -> dict:
        return {cid: s.to_dict() for cid, s in self._shadows.items()}

    @classmethod
    def from_dict(cls, d: dict) -> "ShadowCharacterSystem":
        sys = cls()
        for cid, sd in d.items():
            sys._shadows[cid] = ShadowCharacter.from_dict(sd)
        return sys

    def summary(self) -> dict:
        total = len(self._shadows)
        revealed = sum(1 for s in self._shadows.values() if s.is_revealed)
        return {"total_shadows": total, "revealed": revealed, "unrevealed": total - revealed,
                "total_hooks_planted": sum(len(s.foreshadowing_events) for s in self._shadows.values())}
