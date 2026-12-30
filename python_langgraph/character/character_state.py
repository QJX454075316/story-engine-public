"""
Character State — unified state management for Story Engine v6.
Consolidates UnifiedCharacterState, DynamicState, EmotionalState, and StateManager.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime

# Re-exports from character.py (canonical location for now)
from .character import DynamicState, EmotionalState

# ============================================================
# Sub-components (moved from unified_character_state.py)
# ============================================================

@dataclass
class PhysicalState:
    location: str = ""
    health: str = "正常"
    injuries: List[str] = field(default_factory=list)
    fatigue: int = 0             # 0–10
    appearance_notes: str = ""

    def to_dict(self) -> dict:
        return {"location": self.location, "health": self.health, "injuries": self.injuries, "fatigue": self.fatigue, "appearance_notes": self.appearance_notes}

    @classmethod
    def from_dict(cls, d: dict) -> "PhysicalState":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_prompt_compact(self) -> str:
        parts = [f"位置:{self.location}"] if self.location else []
        if self.health != "正常":
            parts.append(f"健康:{self.health}")
        if self.injuries:
            parts.append(f"伤:{','.join(self.injuries)}")
        if self.fatigue > 5:
            parts.append("疲劳:高")
        return " | ".join(parts) if parts else ""


@dataclass
class EmotionalVector:
    """Multi-layer emotional state (v3: surface/inner/suppressed)."""
    surface: Dict[str, float] = field(default_factory=dict)     # name → 0.0-10.0
    inner: Dict[str, float] = field(default_factory=dict)       # name → 0.0-10.0
    suppressed: Dict[str, float] = field(default_factory=dict)  # name → 0.0-10.0
    dominant_emotion: str = ""
    dominant_intensity: float = 5.0
    volatility: float = 0.0
    reason: str = ""
    timestamp: str = ""

    @property
    def dimensions(self) -> Dict[str, float]:
        return self.surface

    @dimensions.setter
    def dimensions(self, value: Dict[str, float]) -> None:
        self.surface = value

    def get_layer(self, layer: str) -> Dict[str, float]:
        if layer == "inner":
            return self.inner
        elif layer == "suppressed":
            return self.suppressed
        return self.surface

    def to_dict(self) -> dict:
        return {
            "surface": self.surface, "inner": self.inner, "suppressed": self.suppressed,
            "dominant_emotion": self.dominant_emotion, "dominant_intensity": self.dominant_intensity,
            "volatility": self.volatility, "reason": self.reason, "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "EmotionalVector":
        surface = d.get("surface", d.get("dimensions", {}))
        return cls(
            surface=surface, inner=d.get("inner", {}), suppressed=d.get("suppressed", {}),
            dominant_emotion=d.get("dominant_emotion", ""),
            dominant_intensity=d.get("dominant_intensity", 5.0),
            volatility=d.get("volatility", 0.0),
            reason=d.get("reason", ""), timestamp=d.get("timestamp", ""),
        )

    @classmethod
    def from_legacy(cls, emotion_label: str, intensity: int = 5, reason: str = "") -> "EmotionalVector":
        return cls(
            surface={emotion_label: float(intensity)},
            dominant_emotion=emotion_label, dominant_intensity=float(intensity),
            reason=reason, timestamp=datetime.now().isoformat(),
        )

    def set_dimension(self, name: str, value: float, layer: str = "surface") -> None:
        target = self.get_layer(layer)
        target[name] = max(0.0, min(10.0, value))
        self._update_dominant()

    def apply_delta(self, name: str, delta: float, layer: str = "surface") -> None:
        target = self.get_layer(layer)
        current = target.get(name, 5.0)
        target[name] = max(0.0, min(10.0, current + delta))
        if layer == "surface":
            self._update_dominant()

    def set_layer_contrast(self, surface_emotion: str, inner_emotion: str, intensity: float = 7.0) -> None:
        self.surface[surface_emotion] = intensity
        self.inner[inner_emotion] = intensity
        self.suppressed[inner_emotion] = max(3.0, intensity - 2.0)
        self.dominant_emotion = surface_emotion
        self.dominant_intensity = intensity
        self.timestamp = datetime.now().isoformat()

    def _update_dominant(self) -> None:
        all_dims = {**self.surface, **self.inner}
        if not all_dims:
            return
        dominant = max(all_dims.items(), key=lambda x: x[1])
        self.dominant_emotion = dominant[0]
        self.dominant_intensity = dominant[1]

    def to_prompt_compact(self) -> str:
        parts = []
        if self.surface:
            top_surface = sorted(self.surface.items(), key=lambda x: -x[1])[:2]
            parts.append(f"表面: {' '.join(f'{k}({v:.0f})' for k, v in top_surface)}")
        else:
            parts.append("表面: 平静(5)")
        if self.inner:
            top_inner = sorted(self.inner.items(), key=lambda x: -x[1])[:2]
            surface_top = max(self.surface.items(), key=lambda x: x[1])[0] if self.surface else ""
            inner_top = max(self.inner.items(), key=lambda x: x[1])
            if inner_top[0] != surface_top or abs(inner_top[1] - self.surface.get(inner_top[0], 5)) > 2:
                parts.append(f"内心: {' '.join(f'{k}({v:.0f})' for k, v in top_inner)}")
        if self.suppressed:
            high = [(k, v) for k, v in self.suppressed.items() if v >= 5.0]
            if high:
                parts.append(f"压抑: {' '.join(f'{k}({v:.0f})' for k, v in high[:2])}")
        return " | ".join(parts) if parts else "情绪:平静"


@dataclass
class MentalState:
    cognitive_load: int = 3
    obsession_intensity: float = 0.0
    obsession_target: str = ""
    clarity: str = "清晰"
    dominant_thought: str = ""

    def to_dict(self) -> dict:
        return {"cognitive_load": self.cognitive_load, "obsession_intensity": self.obsession_intensity, "obsession_target": self.obsession_target, "clarity": self.clarity, "dominant_thought": self.dominant_thought}

    @classmethod
    def from_dict(cls, d: dict) -> "MentalState":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_prompt_compact(self) -> str:
        parts = []
        if self.cognitive_load > 6:
            parts.append("认知负荷:高")
        if self.clarity != "清晰":
            parts.append(f"思维:{self.clarity}")
        if self.obsession_intensity > 5.0:
            parts.append(f"执念:{self.obsession_target}")
        return " | ".join(parts) if parts else ""


@dataclass
class SocialState:
    current_faction: str = ""
    reputation: Dict[str, str] = field(default_factory=dict)
    social_standing: str = "neutral"
    allies_present: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"current_faction": self.current_faction, "reputation": self.reputation, "social_standing": self.social_standing, "allies_present": self.allies_present}

    @classmethod
    def from_dict(cls, d: dict) -> "SocialState":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_prompt_compact(self) -> str:
        parts = []
        if self.current_faction:
            parts.append(f"所属:{self.current_faction}")
        if self.social_standing != "neutral":
            parts.append(f"社交:{self.social_standing}")
        if self.allies_present:
            parts.append(f"同伴:{','.join(self.allies_present[:3])}")
        return " | ".join(parts) if parts else ""


@dataclass
class GoalSnapshot:
    active_goals: List[Dict[str, Any]] = field(default_factory=list)
    completed_recently: List[str] = field(default_factory=list)
    blocked_goals: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"active_goals": self.active_goals, "completed_recently": self.completed_recently, "blocked_goals": self.blocked_goals}

    @classmethod
    def from_dict(cls, d: dict) -> "GoalSnapshot":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_prompt_compact(self) -> str:
        if not self.active_goals:
            return ""
        parts = [f"{g.get('title','?')}({g.get('progress',0)*100:.0f}%)" for g in self.active_goals[:3]]
        return f"目标: {'; '.join(parts)}"


# ============================================================
# Main data class
# ============================================================

ARC_STAGES = ["refusal_of_call", "crossing_threshold", "trials", "abyss", "transformation", "atonement", "return"]


@dataclass
class UnifiedCharacterState:
    character_id: str
    character_name: str = ""
    physical: PhysicalState = field(default_factory=PhysicalState)
    emotional: EmotionalVector = field(default_factory=EmotionalVector)
    mental: MentalState = field(default_factory=MentalState)
    social: SocialState = field(default_factory=SocialState)
    goals: GoalSnapshot = field(default_factory=GoalSnapshot)
    arc_stage: str = "trials"
    last_updated_chapter: int = 0
    last_updated_at: str = ""

    def to_dict(self) -> dict:
        return {"character_id": self.character_id, "character_name": self.character_name, "physical": self.physical.to_dict(), "emotional": self.emotional.to_dict(), "mental": self.mental.to_dict(), "social": self.social.to_dict(), "goals": self.goals.to_dict(), "arc_stage": self.arc_stage, "last_updated_chapter": self.last_updated_chapter, "last_updated_at": self.last_updated_at or datetime.now().isoformat()}

    @classmethod
    def from_dict(cls, d: dict) -> "UnifiedCharacterState":
        return cls(character_id=d.get("character_id", ""), character_name=d.get("character_name", ""), physical=PhysicalState.from_dict(d.get("physical", {})), emotional=EmotionalVector.from_dict(d.get("emotional", {})), mental=MentalState.from_dict(d.get("mental", {})), social=SocialState.from_dict(d.get("social", {})), goals=GoalSnapshot.from_dict(d.get("goals", {})), arc_stage=d.get("arc_stage", "trials"), last_updated_chapter=d.get("last_updated_chapter", 0), last_updated_at=d.get("last_updated_at", ""))

    @classmethod
    def from_character(cls, character, chapter_id: int = 0) -> "UnifiedCharacterState":
        s = character.static if hasattr(character, 'static') else character
        d = character.dynamic if hasattr(character, 'dynamic') else None
        char_id = getattr(character, 'id', '') or s.name
        physical = PhysicalState()
        if d:
            physical.location = d.current_location or ""
            physical.health = "受伤" if d.current_status and "伤" in d.current_status else "正常"
        emotional = EmotionalVector()
        if d and d.current_emotion:
            emo = d.current_emotion
            label = emo.get("label", "平静") if isinstance(emo, dict) else "平静"
            intensity = emo.get("intensity", 5) if isinstance(emo, dict) else 5
            reason = emo.get("reason", "") if isinstance(emo, dict) else ""
            emotional = EmotionalVector.from_legacy(label, intensity, reason)
        social = SocialState()
        if d and d.relationships_status:
            social.social_standing = d.relationships_status
        goals = GoalSnapshot()
        if d and d.current_goal:
            goals.active_goals = [{"id": "", "title": d.current_goal, "progress": 0.0, "status": "active"}]
        arc_stage = d.growth_stage if d and d.growth_stage else "trials"
        return cls(character_id=char_id, character_name=s.name, physical=physical, emotional=emotional, mental=MentalState(), social=social, goals=goals, arc_stage=arc_stage, last_updated_chapter=chapter_id, last_updated_at=datetime.now().isoformat())

    def apply_event(self, event: "CharacterEvent") -> None:
        from .event_extractor import EventType
        if event.event_type == EventType.EMOTIONAL_SHIFT:
            for dim, delta in event.emotion_deltas.items():
                self.emotional.apply_delta(dim, delta)
            self.emotional.reason = event.description
            self.emotional.volatility = min(1.0, self.emotional.volatility + 0.2)
        elif event.event_type == EventType.PHYSICAL_CHANGE:
            if event.location_change:
                self.physical.location = event.location_change
            if event.injury:
                self.physical.injuries.append(event.injury)
                self.physical.health = "受伤"
        elif event.event_type == EventType.GOAL_UPDATE:
            for gu in event.goal_updates:
                for g in self.goals.active_goals:
                    if g.get("id") == gu.get("id"):
                        g["progress"] = gu.get("progress", g.get("progress", 0))
                        g["status"] = gu.get("status", g.get("status", "active"))
        elif event.event_type == EventType.GROWTH_MILESTONE:
            current_idx = ARC_STAGES.index(self.arc_stage) if self.arc_stage in ARC_STAGES else 0
            if current_idx < len(ARC_STAGES) - 1:
                self.arc_stage = ARC_STAGES[current_idx + 1]
        elif event.event_type == EventType.TRAUMA_EVENT:
            self.emotional.apply_delta("fear", event.trauma_intensity or 3.0)
            self.mental.cognitive_load = min(10, self.mental.cognitive_load + 3)
        elif event.event_type == EventType.APPEARANCE_CHANGE:
            self.physical.appearance_notes = event.description
        elif event.event_type == EventType.POWER_CHANGE:
            if event.power_delta:
                self.social.reputation = min(10, max(0, self.social.reputation + event.power_delta))
        self.last_updated_at = datetime.now().isoformat()

    def diff(self, previous: "UnifiedCharacterState") -> Dict[str, Any]:
        changes = {}
        if self.physical.location != previous.physical.location:
            changes["location"] = {"from": previous.physical.location, "to": self.physical.location}
        if self.physical.health != previous.physical.health:
            changes["health"] = {"from": previous.physical.health, "to": self.physical.health}
        if self.emotional.dominant_emotion != previous.emotional.dominant_emotion:
            changes["emotion"] = {"from": f"{previous.emotional.dominant_emotion}({previous.emotional.dominant_intensity:.0f})", "to": f"{self.emotional.dominant_emotion}({self.emotional.dominant_intensity:.0f})"}
        if self.arc_stage != previous.arc_stage:
            changes["arc_stage"] = {"from": previous.arc_stage, "to": self.arc_stage}
        return changes

    def to_prompt_compact(self) -> str:
        parts = []
        p = self.physical.to_prompt_compact()
        if p:
            parts.append(p)
        parts.append(self.emotional.to_prompt_compact())
        m = self.mental.to_prompt_compact()
        if m:
            parts.append(m)
        s = self.social.to_prompt_compact()
        if s:
            parts.append(s)
        g = self.goals.to_prompt_compact()
        if g:
            parts.append(g)
        if self.arc_stage:
            labels = {"refusal_of_call": "拒绝召唤", "crossing_threshold": "跨越门槛", "trials": "试炼中", "abyss": "深渊", "transformation": "转型", "atonement": "赎罪", "return": "回归"}
            parts.append(f"角色弧:{labels.get(self.arc_stage, self.arc_stage)}")
        return f"[{self.character_name}] " + " | ".join(parts)


class StateManager:
    """Manages UnifiedCharacterState instances with optional SQLite persistence."""

    def __init__(self, db=None):
        self._db = db
        self._cache: Dict[str, UnifiedCharacterState] = {}

    def get(self, character_id: str, work_id: str = "") -> Optional[UnifiedCharacterState]:
        if character_id in self._cache:
            return self._cache[character_id]
        if self._db:
            row = self._db.get_character_state_v2(character_id, work_id=work_id)
            if row:
                self._cache[character_id] = UnifiedCharacterState.from_dict(row)
                return self._cache[character_id]
        return None

    def get_or_create(self, character, chapter_id: int = 0) -> UnifiedCharacterState:
        char_id = getattr(character, 'id', '') or character.static.name
        existing = self.get(char_id)
        if existing:
            return existing
        state = UnifiedCharacterState.from_character(character, chapter_id)
        self._cache[char_id] = state
        return state

    def save(self, state: UnifiedCharacterState, work_id: str = "") -> None:
        self._cache[state.character_id] = state
        if self._db:
            self._db.upsert_character_state_v2(state.to_dict(), work_id=work_id)

    def save_all(self, states: List[UnifiedCharacterState], work_id: str = "") -> None:
        for s in states:
            self.save(s, work_id=work_id)

