"""
World State Database - SQLite-backed structured world data.
Phase 1 MVP foundation layer for the Narrative OS architecture.

Schema: works, world_entities, entity_relationships, story_events,
        arc_definitions, chapter_records, character_states
"""

import os
import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager, suppress
from datetime import datetime
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from ..core.logger import get_logger as _get_logger
from .db import (
    ArcDBMixin,
    ArtifactDBMixin,
    BehaviorDBMixin,
    ChapterDBMixin,
    CharacterStateDBMixin,
    ConflictDBMixin,
    CriticScoreDBMixin,
    DocumentDBMixin,
    EntityDBMixin,
    EventDBMixin,
    ExportDBMixin,
    GoalDBMixin,
    GraphDBMixin,
    InventoryDBMixin,
    KnowledgeDBMixin,
    MemoryDBMixin,
    MigrationDBMixin,
    PublishDBMixin,
    SchedulerDBMixin,
    SceneDBMixin,
    SuspenseDBMixin,
    WorkDBMixin,
)
_logger = _get_logger("world.world_state_db")



# ============================================================
# Data Classes
# ============================================================

@dataclass
class WorldEntity:
    """A world entity: character, faction, location, item, concept, etc."""
    id: str
    work_id: str
    entity_type: str       # character, faction, location, item, concept, rule
    name: str
    properties: Dict[str, Any] = field(default_factory=dict)
    parent_id: Optional[str] = None
    importance: float = 0.5
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "work_id": self.work_id,
            "entity_type": self.entity_type, "name": self.name,
            "properties": self.properties, "parent_id": self.parent_id,
            "importance": self.importance,
            "created_at": self.created_at, "updated_at": self.updated_at,
        }

    @classmethod
    def from_row(cls, row: tuple) -> "WorldEntity":
        return cls(
            id=row[0], work_id=row[1], entity_type=row[2], name=row[3],
            properties=json.loads(row[4]) if row[4] else {},
            parent_id=row[5], importance=row[6] or 0.5,
            created_at=row[7] or "", updated_at=row[8] or "",
        )


@dataclass
class RelationshipEntry:
    """A relationship between two world entities."""
    id: str
    work_id: str
    source_id: str
    target_id: str
    relation_type: str     # ally, enemy, family, mentor, rival, member_of, located_in, etc.
    intensity: int = 5     # 1-10 scale
    properties: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "work_id": self.work_id,
            "source_id": self.source_id, "target_id": self.target_id,
            "relation_type": self.relation_type, "intensity": self.intensity,
            "properties": self.properties, "created_at": self.created_at,
        }

    @classmethod
    def from_row(cls, row: tuple) -> "RelationshipEntry":
        return cls(
            id=row[0], work_id=row[1], source_id=row[2], target_id=row[3],
            relation_type=row[4], intensity=row[5] or 5,
            properties=json.loads(row[6]) if row[6] else {},
            created_at=row[7] or "",
        )


@dataclass
class StoryEvent:
    """A story event: plot point, character action, world event, etc."""
    id: str
    work_id: str
    chapter_id: Optional[str] = None
    event_type: str = "plot"     # plot, character, world, conflict, revelation
    title: str = ""
    description: str = ""
    characters: List[str] = field(default_factory=list)  # character names
    location: Optional[str] = None
    importance: int = 5          # 1-10 scale
    created_at: str = ""
    status: str = "pending"      # pending, active, completed, skipped
    arc_ids: List[str] = field(default_factory=list)
    state_changes: Dict[str, Any] = field(default_factory=dict)
    relationship_changes: List[Dict] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "work_id": self.work_id,
            "chapter_id": self.chapter_id, "event_type": self.event_type,
            "title": self.title, "description": self.description,
            "characters": self.characters, "location": self.location,
            "importance": self.importance, "created_at": self.created_at,
            "status": self.status,
            "arc_ids": self.arc_ids,
            "state_changes": self.state_changes,
            "relationship_changes": self.relationship_changes,
        }

    @classmethod
    def from_row(cls, row: tuple) -> "StoryEvent":
        return cls(
            id=row[0], work_id=row[1], chapter_id=row[2],
            event_type=row[3], title=row[4], description=row[5] or "",
            characters=json.loads(row[6]) if row[6] else [],
            location=row[7], importance=row[8] or 5,
            created_at=row[9] or "", status=row[10] or "pending",
            arc_ids=json.loads(row[11]) if len(row) > 11 and row[11] else [],
            state_changes=json.loads(row[12]) if len(row) > 12 and row[12] else {},
            relationship_changes=json.loads(row[13]) if len(row) > 13 and row[13] else [],
        )


@dataclass
class ArcDefinition:
    """A hierarchical story arc at any level."""
    id: str
    work_id: str
    parent_id: Optional[str] = None
    level: str = "chapter"   # endgame, world, main, volume, chapter, scene, dialogue
    title: str = ""
    description: str = ""
    status: str = "planned"  # planned, active, completed, paused
    arc_order: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    arc_type: str = "plot_arc"  # character_arc / relationship_arc / mystery_arc / conflict_arc / plot_arc
    current_progress: float = 0.0
    start_chapter: Optional[int] = None
    end_chapter: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "work_id": self.work_id,
            "parent_id": self.parent_id, "level": self.level,
            "title": self.title, "description": self.description,
            "status": self.status, "arc_order": self.arc_order,
            "metadata": self.metadata,
            "created_at": self.created_at, "updated_at": self.updated_at,
            "arc_type": self.arc_type,
            "current_progress": self.current_progress,
            "start_chapter": self.start_chapter,
            "end_chapter": self.end_chapter,
        }

    @classmethod
    def from_row(cls, row: tuple) -> "ArcDefinition":
        return cls(
            id=row[0], work_id=row[1], parent_id=row[2],
            level=row[3], title=row[4], description=row[5] or "",
            status=row[6] or "planned", arc_order=row[7] or 0,
            metadata=json.loads(row[8]) if row[8] else {},
            created_at=row[9] or "", updated_at=row[10] or "",
            arc_type=row[11] or "plot_arc" if len(row) > 11 else "plot_arc",
            current_progress=row[12] if len(row) > 12 and row[12] else 0.0,
            start_chapter=row[13] if len(row) > 13 and row[13] else None,
            end_chapter=row[14] if len(row) > 14 and row[14] else None,
        )


@dataclass
class SceneRecord:
    """A scene planned within a chapter (v3: beats, goals, tension)."""
    id: str
    work_id: str
    chapter_id: Optional[str] = None
    arc_id: Optional[str] = None
    scene_order: int = 0
    title: str = ""
    objective: str = ""
    conflict: str = ""
    reveal: str = ""
    emotional_change: str = ""
    relationship_change: str = ""
    characters: List[str] = field(default_factory=list)
    location: str = ""
    status: str = "planned"
    word_count_target: int = 800
    # v3 fields
    reader_goal: str = ""
    emotion_goal: str = ""
    drama_type: str = ""
    beats: List[dict] = field(default_factory=list)
    tension_start: float = 50.0
    tension_end: float = 60.0
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "work_id": self.work_id,
            "chapter_id": self.chapter_id, "arc_id": self.arc_id,
            "scene_order": self.scene_order, "title": self.title,
            "objective": self.objective, "conflict": self.conflict,
            "reveal": self.reveal, "emotional_change": self.emotional_change,
            "relationship_change": self.relationship_change,
            "characters": self.characters, "location": self.location,
            "status": self.status, "word_count_target": self.word_count_target,
            "reader_goal": self.reader_goal, "emotion_goal": self.emotion_goal,
            "drama_type": self.drama_type, "beats": self.beats,
            "tension_start": self.tension_start, "tension_end": self.tension_end,
            "created_at": self.created_at,
        }

    @classmethod
    def from_row(cls, row: tuple) -> "SceneRecord":
        chars = json.loads(row[11]) if row[11] else []
        beats_raw = row[19] if len(row) > 19 else None
        beats = json.loads(beats_raw) if beats_raw and isinstance(beats_raw, str) else (beats_raw if isinstance(beats_raw, list) else [])
        return cls(
            id=row[0], work_id=row[1], chapter_id=row[2],
            arc_id=row[3], scene_order=row[4] or 0,
            title=row[5] or "", objective=row[6] or "",
            conflict=row[7] or "", reveal=row[8] or "",
            emotional_change=row[9] or "", relationship_change=row[10] or "",
            characters=chars, location=row[12] or "",
            status=row[13] or "planned", word_count_target=row[14] or 800,
            reader_goal=(row[16] or "") if len(row) > 16 else "",
            emotion_goal=(row[17] or "") if len(row) > 17 else "",
            drama_type=(row[18] or "") if len(row) > 18 else "",
            beats=beats,
            tension_start=float(row[20] or 50) if len(row) > 20 else 50.0,
            tension_end=float(row[21] or 60) if len(row) > 21 else 60.0,
            created_at=row[15] or "",
        )


@dataclass
class CharacterStateRecord:
    """Runtime character state stored in DB."""
    id: str
    work_id: str
    character_id: str       # entity id or name
    power_level: int = 10
    emotional_state: str = "平静"
    location: str = ""
    active_goals: List[str] = field(default_factory=list)
    last_seen_chapter: Optional[str] = None
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "work_id": self.work_id,
            "character_id": self.character_id, "power_level": self.power_level,
            "emotional_state": self.emotional_state, "location": self.location,
            "active_goals": self.active_goals,
            "last_seen_chapter": self.last_seen_chapter,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_row(cls, row: tuple) -> "CharacterStateRecord":
        return cls(
            id=row[0], work_id=row[1], character_id=row[2],
            power_level=row[3] or 10, emotional_state=row[4] or "平静",
            location=row[5] or "",
            active_goals=json.loads(row[6]) if row[6] else [],
            last_seen_chapter=row[7], updated_at=row[8] or "",
        )


# ============================================================
# v6 Extended data classes
# ============================================================


@dataclass
class ItemInstance:
    """Trackable item with owner, status, and history."""
    id: str
    work_id: str
    name: str
    item_type: str = ""           # weapon, artifact, consumable, key_item, misc
    owner_id: str = ""            # current owner (entity id)
    location: str = ""            # current location if not held
    status: str = "active"        # active, lost, destroyed, transferred
    properties: Dict[str, Any] = field(default_factory=dict)
    history: List[Dict[str, Any]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def create(cls, work_id: str, name: str, item_type: str = "misc",
               owner_id: str = "", **props) -> "ItemInstance":
        now = _now()
        return cls(
            id=_uid("item"), work_id=work_id, name=name,
            item_type=item_type, owner_id=owner_id,
            properties=props, created_at=now, updated_at=now,
        )

    def transfer_to(self, new_owner: str, reason: str = "") -> None:
        self.history.append({
            "action": "transfer", "from": self.owner_id, "to": new_owner,
            "reason": reason, "timestamp": _now(),
        })
        self.owner_id = new_owner
        self.updated_at = _now()


@dataclass
class LocationConnection:
    """Connection between two locations in the world."""
    from_location: str
    to_location: str
    distance: float = 1.0           # relative distance
    travel_method: str = ""          # walking, flying, teleport, etc.
    travel_time: str = ""            # human-readable (e.g. "3天", "半日")
    path_description: str = ""       # what the path looks like
    danger_level: int = 0            # 0-10
    requires_key: bool = False       # needs special item/permission
    properties: Dict[str, Any] = field(default_factory=dict)


@dataclass
class WorldHistoryEvent:
    """Significant historical event in the world timeline."""
    id: str
    work_id: str
    title: str
    description: str = ""
    era: str = ""                    # which era/period
    relative_time: str = ""          # e.g. "300年前", "before_chapter_5"
    impact_score: float = 0.5        # 0-1, how much this shapes current world
    affected_entities: List[str] = field(default_factory=list)
    related_events: List[str] = field(default_factory=list)
    properties: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    @classmethod
    def create(cls, work_id: str, title: str, description: str = "",
               era: str = "", impact_score: float = 0.5) -> "WorldHistoryEvent":
        return cls(
            id=_uid("hist"), work_id=work_id, title=title,
            description=description, era=era, impact_score=impact_score,
            created_at=_now(),
        )


# ============================================================
# SQLite Schema
# ============================================================

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS works (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '未命名',
    genre TEXT NOT NULL DEFAULT '其他',
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS world_entities (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    name TEXT NOT NULL,
    properties TEXT NOT NULL DEFAULT '{}',
    parent_id TEXT,
    importance REAL NOT NULL DEFAULT 0.5,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);

CREATE INDEX IF NOT EXISTS idx_entities_work_type ON world_entities(work_id, entity_type);
CREATE INDEX IF NOT EXISTS idx_entities_parent ON world_entities(work_id, parent_id);
CREATE INDEX IF NOT EXISTS idx_entities_name ON world_entities(work_id, name);

CREATE TABLE IF NOT EXISTS entity_relationships (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    intensity INTEGER NOT NULL DEFAULT 5,
    properties TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id),
    FOREIGN KEY (source_id) REFERENCES world_entities(id),
    FOREIGN KEY (target_id) REFERENCES world_entities(id)
);

CREATE INDEX IF NOT EXISTS idx_rel_source ON entity_relationships(source_id);
CREATE INDEX IF NOT EXISTS idx_rel_target ON entity_relationships(target_id);

CREATE TABLE IF NOT EXISTS story_events (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    chapter_id TEXT,
    event_type TEXT NOT NULL DEFAULT 'plot',
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    characters TEXT NOT NULL DEFAULT '[]',
    location TEXT,
    importance INTEGER NOT NULL DEFAULT 5,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    FOREIGN KEY (work_id) REFERENCES works(id)
);

CREATE INDEX IF NOT EXISTS idx_events_work_type ON story_events(work_id, event_type);
CREATE INDEX IF NOT EXISTS idx_events_characters ON story_events(work_id);

CREATE TABLE IF NOT EXISTS arc_definitions (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    parent_id TEXT,
    level TEXT NOT NULL DEFAULT 'chapter',
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned',
    arc_order INTEGER NOT NULL DEFAULT 0,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id),
    FOREIGN KEY (parent_id) REFERENCES arc_definitions(id)
);

CREATE INDEX IF NOT EXISTS idx_arcs_work_level ON arc_definitions(work_id, level, status);
CREATE INDEX IF NOT EXISTS idx_arcs_parent ON arc_definitions(work_id, parent_id);

CREATE TABLE IF NOT EXISTS chapter_records (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    arc_id TEXT,
    title TEXT NOT NULL DEFAULT '',
    content_preview TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0,
    tension_before INTEGER NOT NULL DEFAULT 50,
    tension_after INTEGER NOT NULL DEFAULT 50,
    chapter_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id),
    FOREIGN KEY (arc_id) REFERENCES arc_definitions(id)
);

CREATE INDEX IF NOT EXISTS idx_chapters_work ON chapter_records(work_id, chapter_order);

CREATE TABLE IF NOT EXISTS publish_records (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'fanqie',
    platform_book_id TEXT NOT NULL DEFAULT '',
    platform_chapter_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    content_hash TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    scheduled_at TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);

CREATE INDEX IF NOT EXISTS idx_publish_work_status ON publish_records(work_id, status, scheduled_at);

CREATE TABLE IF NOT EXISTS publish_schedule (
    work_id TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'fanqie',
    config_json TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (work_id, platform)
);

CREATE TABLE IF NOT EXISTS character_states (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    power_level INTEGER NOT NULL DEFAULT 10,
    emotional_state TEXT NOT NULL DEFAULT '平静',
    location TEXT NOT NULL DEFAULT '',
    active_goals TEXT NOT NULL DEFAULT '[]',
    last_seen_chapter TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);

CREATE INDEX IF NOT EXISTS idx_charstate_work ON character_states(work_id, character_id);

-- Memory layers support table
CREATE TABLE IF NOT EXISTS memory_items (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    layer TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    importance INTEGER NOT NULL DEFAULT 5,
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);

CREATE INDEX IF NOT EXISTS idx_memory_char_layer ON memory_items(work_id, character_id, layer);

-- Character goals (autonomous decision-making)
CREATE TABLE IF NOT EXISTS character_goals (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    priority INTEGER NOT NULL DEFAULT 2,
    category TEXT NOT NULL DEFAULT 'short_term',
    progress REAL NOT NULL DEFAULT 0.0,
    parent_goal_id TEXT,
    sub_goal_ids TEXT NOT NULL DEFAULT '[]',
    blocking_goal_ids TEXT NOT NULL DEFAULT '[]',
    milestones TEXT NOT NULL DEFAULT '[]',
    motivation TEXT NOT NULL DEFAULT '',
    deadline TEXT,
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_goals_char ON character_goals(work_id, character_id, status);

-- Active conflicts (autonomous decision-making)
CREATE TABLE IF NOT EXISTS active_conflicts (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    conflict_type TEXT NOT NULL DEFAULT 'relationship',
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    participant_ids TEXT NOT NULL DEFAULT '[]',
    goal_ids TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'latent',
    escalation_level INTEGER NOT NULL DEFAULT 1,
    stakes TEXT NOT NULL DEFAULT '',
    origin_event TEXT NOT NULL DEFAULT '',
    events TEXT NOT NULL DEFAULT '[]',
    tension_contribution INTEGER NOT NULL DEFAULT 0,
    resolution_summary TEXT NOT NULL DEFAULT '',
    template_used TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_conflicts_work ON active_conflicts(work_id, status);

-- Document tables for V1 JSON data (write-through from SQLite to JSON files)
CREATE TABLE IF NOT EXISTS character_profiles (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    name TEXT NOT NULL,
    profile_data TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_charprof_work ON character_profiles(work_id, name);

CREATE TABLE IF NOT EXISTS worldview_snapshots (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    worldview_data TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_worldview_work ON worldview_snapshots(work_id);

CREATE TABLE IF NOT EXISTS timeline_snapshots (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    timeline_data TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_timeline_work ON timeline_snapshots(work_id);

CREATE TABLE IF NOT EXISTS outline_snapshots (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    outline_data TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_outline_work ON outline_snapshots(work_id);

-- Scheduler audit log
CREATE TABLE IF NOT EXISTS scheduler_log (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    task_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed',
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_schedlog_work ON scheduler_log(work_id, task_type);

-- Character behaviors (Novel Agent 2.0)
CREATE TABLE IF NOT EXISTS character_behaviors (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    behavior_data TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_behaviors_char ON character_behaviors(work_id, character_id);

-- Unified character states v2 (Novel Agent 2.0)
CREATE TABLE IF NOT EXISTS character_states_v2 (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    character_name TEXT NOT NULL DEFAULT '',
    state_data TEXT NOT NULL DEFAULT '{}',
    last_updated_chapter INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_statesv2_char ON character_states_v2(work_id, character_id);

-- Relationship matrices (Novel Agent 2.0)
CREATE TABLE IF NOT EXISTS relationship_matrices (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    matrix_data TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_relmat_pair ON relationship_matrices(work_id, source_id, target_id);

-- Chapter event extraction log (Novel Agent 2.0)
CREATE TABLE IF NOT EXISTS chapter_events_log (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    chapter_id INTEGER NOT NULL,
    events_data TEXT NOT NULL DEFAULT '[]',
    update_summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_chevents_work ON chapter_events_log(work_id, chapter_id);

-- Scene planning table (Novel Agent 2.0)
CREATE TABLE IF NOT EXISTS scenes (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    chapter_id TEXT,
    arc_id TEXT,
    scene_order INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL DEFAULT '',
    objective TEXT NOT NULL DEFAULT '',
    conflict TEXT NOT NULL DEFAULT '',
    reveal TEXT NOT NULL DEFAULT '',
    emotional_change TEXT NOT NULL DEFAULT '',
    relationship_change TEXT NOT NULL DEFAULT '',
    characters TEXT NOT NULL DEFAULT '[]',
    location TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned',
    word_count_target INTEGER NOT NULL DEFAULT 800,
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_scenes_work ON scenes(work_id, chapter_id, scene_order);

-- v4 P8: Fact Memory
CREATE TABLE IF NOT EXISTS story_facts (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL DEFAULT '',
    fact_type TEXT NOT NULL DEFAULT 'EVENT_FACT',
    content TEXT NOT NULL DEFAULT '',
    source_chapter INTEGER NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 1.0,
    importance INTEGER NOT NULL DEFAULT 5,
    visibility TEXT NOT NULL DEFAULT 'all',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_facts_work ON story_facts(work_id, source_chapter);

CREATE TABLE IF NOT EXISTS character_knowledge (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    fact_id TEXT NOT NULL,
    character_name TEXT NOT NULL,
    knowledge_state TEXT NOT NULL DEFAULT 'unknown',
    revealed_chapter INTEGER,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (fact_id) REFERENCES story_facts(id)
);
CREATE INDEX IF NOT EXISTS idx_knowledge_char ON character_knowledge(work_id, character_name, knowledge_state);

-- v4 P9: Arc State Machine
CREATE TABLE IF NOT EXISTS arc_states (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL DEFAULT '',
    arc_id TEXT NOT NULL,
    state_name TEXT NOT NULL,
    state_type TEXT NOT NULL DEFAULT 'character_arc',
    entered_chapter INTEGER NOT NULL DEFAULT 0,
    entered_at TEXT NOT NULL,
    FOREIGN KEY (arc_id) REFERENCES arc_definitions(id)
);
CREATE INDEX IF NOT EXISTS idx_arc_states_arc ON arc_states(arc_id, entered_chapter);

-- v4 P10: Critic Scores
CREATE TABLE IF NOT EXISTS critic_scores (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    chapter_id INTEGER NOT NULL,
    overall_score INTEGER NOT NULL DEFAULT 70,
    consistency INTEGER DEFAULT 70,
    character_fidelity INTEGER DEFAULT 70,
    scene_completeness INTEGER DEFAULT 70,
    pacing INTEGER DEFAULT 70,
    emotion INTEGER DEFAULT 70,
    issues_data TEXT NOT NULL DEFAULT '[]',
    passed INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_critic_work ON critic_scores(work_id, chapter_id);

-- v4 P11: Story Fact Graph (knowledge graph nodes and edges)
CREATE TABLE IF NOT EXISTS graph_nodes (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL DEFAULT '',
    node_type TEXT NOT NULL DEFAULT 'event',
    label TEXT NOT NULL DEFAULT '',
    properties TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gnodes_work ON graph_nodes(work_id, node_type);

CREATE TABLE IF NOT EXISTS graph_edges (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    relation_type TEXT NOT NULL DEFAULT 'connects_to',
    properties TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gedges_work ON graph_edges(work_id);
CREATE INDEX IF NOT EXISTS idx_gedges_source ON graph_edges(source_id);
CREATE INDEX IF NOT EXISTS idx_gedges_target ON graph_edges(target_id);

-- v4 P12: Suspense Engine
CREATE TABLE IF NOT EXISTS suspense_items (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL DEFAULT '',
    created_chapter INTEGER NOT NULL DEFAULT 0,
    urgency INTEGER NOT NULL DEFAULT 5,
    expected_resolution_start INTEGER NOT NULL DEFAULT 0,
    expected_resolution_end INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open',
    related_facts TEXT NOT NULL DEFAULT '[]',
    related_characters TEXT NOT NULL DEFAULT '[]',
    resolution_summary TEXT NOT NULL DEFAULT '',
    resolved_chapter INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_suspense_work ON suspense_items(work_id, status);

-- v6 Item, Location, and History tables
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    name TEXT NOT NULL,
    item_type TEXT NOT NULL DEFAULT 'misc',
    owner_id TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    properties TEXT NOT NULL DEFAULT '{}',
    history TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_items_work_owner ON items(work_id, owner_id);
CREATE INDEX IF NOT EXISTS idx_items_work_location ON items(work_id, location);

CREATE TABLE IF NOT EXISTS location_connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    work_id TEXT NOT NULL,
    from_location TEXT NOT NULL,
    to_location TEXT NOT NULL,
    distance REAL NOT NULL DEFAULT 1.0,
    travel_method TEXT NOT NULL DEFAULT '',
    travel_time TEXT NOT NULL DEFAULT '',
    path_description TEXT NOT NULL DEFAULT '',
    danger_level INTEGER NOT NULL DEFAULT 0,
    requires_key INTEGER NOT NULL DEFAULT 0,
    properties TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_loc_conn_work_from ON location_connections(work_id, from_location);

CREATE TABLE IF NOT EXISTS world_history_events (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    era TEXT NOT NULL DEFAULT '',
    relative_time TEXT NOT NULL DEFAULT '',
    impact_score REAL NOT NULL DEFAULT 0.5,
    affected_entities TEXT NOT NULL DEFAULT '[]',
    related_events TEXT NOT NULL DEFAULT '[]',
    properties TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_world_hist_work_era ON world_history_events(work_id, era);

-- Generic persisted outputs from pluggable engines (analytics, checks, routers, etc.)
CREATE TABLE IF NOT EXISTS engine_artifacts (
    id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    chapter_id INTEGER,
    data TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (work_id) REFERENCES works(id)
);
CREATE INDEX IF NOT EXISTS idx_engine_artifacts_work_type ON engine_artifacts(work_id, artifact_type, chapter_id);
"""


# 自然键唯一索引：(索引名, 表, 键列, 可选的 WHERE 谓词)。
#
# 建库时 _apply_natural_key_indexes 会先按同样的键清掉历史重复行再建索引，所以
# 只能收录「写入口唯一」的表——每张表在全项目里必须只有 upsert 一处 INSERT，
# 否则那些纯 INSERT 的调用方会立刻撞 IntegrityError。
#
# chapter_records 的 chapter_order = 0 是「没编号」的哨兵值，同一作品可以有多条，
# 所以那条索引必须带 WHERE chapter_order > 0 的部分谓词；upsert_chapter_record 的
# 查重条件也是 order > 0，两边对齐。
NATURAL_KEY_INDEXES = (
    ("uq_character_profiles_work_name", "character_profiles", ("work_id", "name"), ""),
    ("uq_character_states_work_char", "character_states", ("work_id", "character_id"), ""),
    ("uq_character_states_v2_work_char", "character_states_v2", ("work_id", "character_id"), ""),
    ("uq_character_behaviors_work_char", "character_behaviors", ("work_id", "character_id"), ""),
    ("uq_relationship_matrices_work_pair", "relationship_matrices",
     ("work_id", "source_id", "target_id"), ""),
    ("uq_character_knowledge_fact_char", "character_knowledge",
     ("fact_id", "character_name"), ""),
    ("uq_chapter_records_work_order", "chapter_records",
     ("work_id", "chapter_order"), "chapter_order > 0"),
    ("uq_publish_records_work_chapter_platform", "publish_records",
     ("work_id", "chapter_id", "platform"), ""),
)


# ============================================================
# WorldStateDB
# ============================================================

def _uid(prefix: str = "") -> str:
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    r = uuid.uuid4().hex[:6]
    return f"{prefix}_{ts}_{r}" if prefix else f"{ts}_{r}"


def _now() -> str:
    return datetime.now().isoformat()


class WorldStateDB(
    WorkDBMixin,
    EntityDBMixin,
    CharacterStateDBMixin,
    MemoryDBMixin,
    GoalDBMixin,
    ConflictDBMixin,
    DocumentDBMixin,
    SchedulerDBMixin,
    MigrationDBMixin,
    BehaviorDBMixin,
    KnowledgeDBMixin,
    CriticScoreDBMixin,
    GraphDBMixin,
    SuspenseDBMixin,
    InventoryDBMixin,
    ExportDBMixin,
    ArcDBMixin,
    EventDBMixin,
    SceneDBMixin,
    ChapterDBMixin,
    ArtifactDBMixin,
    PublishDBMixin,
):
    """SQLite-backed world state database."""

    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            user_data = os.environ.get("ELECTRON_USER_DATA")
            if user_data:
                db_path = os.path.join(user_data, "world_state.db")
            else:
                db_path = os.path.join(
                    os.path.expanduser("~"), ".ai-novel-agent", "world_state.db"
                )
        db_dir = os.path.dirname(db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        self.db_path = db_path
        # OPT-01: thread-local connections so Stage 2 planning tasks running under
        # asyncio.to_thread each get their own SQLite connection. WAL mode + a
        # busy_timeout let those per-thread connections write concurrently safely.
        self._local = threading.local()
        self._connections: Dict[int, sqlite3.Connection] = {}
        self._connections_lock = threading.Lock()
        # R2-01: WAL keeps readers concurrent, but writes still need one business
        # transaction at a time so parallel planning engines cannot interleave
        # artifact/chapter/world-state updates in timing-dependent ways.
        self._write_lock = threading.RLock()
        # v7.2 P7: write-lock contention observability. Track how long callers
        # wait to acquire the write lock so parallel-planning contention is
        # visible in structured logs / stats instead of being invisible.
        self._lock_wait_stats_lock = threading.Lock()
        self._lock_wait_warn_ms = float(os.environ.get("WORLD_DB_LOCK_WARN_MS", "50") or 50)
        self._lock_wait_stats = {
            "acquire_count": 0,
            "contended_count": 0,
            "warn_count": 0,
            "total_wait_ms": 0.0,
            "max_wait_ms": 0.0,
        }
        self._init_schema()

    @property
    def _conn(self) -> Optional[sqlite3.Connection]:
        return getattr(self._local, "conn", None)

    @_conn.setter
    def _conn(self, value: Optional[sqlite3.Connection]) -> None:
        self._local.conn = value

    def _apply_natural_key_indexes(self, conn: sqlite3.Connection) -> None:
        """给「应用层本来就当唯一」的自然键补上唯一索引。

        31 张表只有 id 主键，(work_id, name) 这类真正的业务键全靠 upsert 手工
        SELECT-then-INSERT 保证：并发下两个线程同时查不到就各插一行，此后 upsert
        永远只更新其中一行，另一行成了读不到也删不掉的幽灵数据。

        只收录写入口唯一（全项目仅 upsert 一处 INSERT）的表。往 NATURAL_KEY_INDEXES
        里加新表之前，先确认那张表没有别的纯 INSERT 生产调用方——否则加上索引它们
        会直接抛 IntegrityError。
        """
        for index_name, table, cols, where in NATURAL_KEY_INDEXES:
            try:
                self._dedupe_natural_key(conn, table, cols, where)
                where_sql = f" WHERE {where}" if where else ""
                conn.execute(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS {index_name} "
                    f"ON {table} ({', '.join(cols)}){where_sql}"
                )
            except sqlite3.Error as exc:
                # 建不上索引不该让整个库打不开——退回应用层去重，但要留痕
                _logger.warning(f"natural-key index {index_name} skipped: {exc}")

    @staticmethod
    def _dedupe_natural_key(conn: sqlite3.Connection, table: str,
                            cols: tuple, where: str) -> None:
        """同一自然键只保留最早那行——upsert 更新的就是它，它才携带当前数据。

        键列含 NULL 的行一概不碰：唯一索引把 NULL 视为互不相同，GROUP BY 却会
        把它们并成一组，照删会删掉数据库本来允许的行。
        """
        conditions = [" AND ".join(f"{col} IS NOT NULL" for col in cols)]
        if where:
            conditions.append(where)
        cond_sql = " AND ".join(conditions)
        group_sql = ", ".join(cols)
        cursor = conn.execute(
            f"DELETE FROM {table} WHERE {cond_sql} AND rowid NOT IN "
            f"(SELECT MIN(rowid) FROM {table} WHERE {cond_sql} GROUP BY {group_sql})"
        )
        if cursor.rowcount > 0:
            _logger.warning(
                f"{table}: dropped {cursor.rowcount} duplicate row(s) on "
                f"({group_sql}) before creating the unique index"
            )

    def _init_schema(self) -> None:
        conn = self.get_conn()
        conn.executescript(SCHEMA_SQL)
        # --- Column migrations for existing tables ---
        # arc_definitions: added arc_type, current_progress, start_chapter, end_chapter
        for col, col_type in [
            ("arc_type", "TEXT NOT NULL DEFAULT 'plot_arc'"),
            ("current_progress", "REAL NOT NULL DEFAULT 0.0"),
            ("start_chapter", "INTEGER"),
            ("end_chapter", "INTEGER"),
        ]:
            try:
                conn.execute(f"ALTER TABLE arc_definitions ADD COLUMN {col} {col_type}")
            except sqlite3.OperationalError:
                pass  # column already exists
        # story_events: added arc_ids, state_changes, relationship_changes
        for col, col_type in [
            ("arc_ids", "TEXT NOT NULL DEFAULT '[]'"),
            ("state_changes", "TEXT NOT NULL DEFAULT '{}'"),
            ("relationship_changes", "TEXT NOT NULL DEFAULT '[]'"),
        ]:
            try:
                conn.execute(f"ALTER TABLE story_events ADD COLUMN {col} {col_type}")
            except sqlite3.OperationalError:
                pass
        # scenes v3: added reader_goal, emotion_goal, drama_type, beats, tension_start, tension_end
        for col, col_type in [
            ("reader_goal", "TEXT NOT NULL DEFAULT ''"),
            ("emotion_goal", "TEXT NOT NULL DEFAULT ''"),
            ("drama_type", "TEXT NOT NULL DEFAULT ''"),
            ("beats", "TEXT NOT NULL DEFAULT '[]'"),
            ("tension_start", "REAL NOT NULL DEFAULT 50.0"),
            ("tension_end", "REAL NOT NULL DEFAULT 60.0"),
        ]:
            try:
                conn.execute(f"ALTER TABLE scenes ADD COLUMN {col} {col_type}")
            except sqlite3.OperationalError:
                pass
        # DDL exemption: schema creation/migration runs once at connection init,
        # single-threaded and before any parallel planning, so it stays outside
        # write_transaction() (executescript() auto-commits and would clash with an
        # explicit transaction). All *domain* writes go through write_transaction().
        self._apply_natural_key_indexes(conn)
        conn.commit()

    def get_conn(self) -> sqlite3.Connection:
        conn = self._conn
        if conn is not None and self._is_current_thread_connection_registered(conn):
            return conn
        if conn is not None:
            self._conn = None
        if self._conn is None:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            self._conn = conn
            self._register_thread_connection(conn)
        return self._conn

    def _register_thread_connection(self, conn: sqlite3.Connection) -> None:
        with self._connections_lock:
            self._connections[threading.get_ident()] = conn

    def _is_current_thread_connection_registered(self, conn: sqlite3.Connection) -> bool:
        with self._connections_lock:
            return self._connections.get(threading.get_ident()) is conn

    def close(self) -> None:
        self.close_all_connections()

    def close_thread_connection(self) -> None:
        """Close only the SQLite connection owned by the current thread."""
        conn = self._conn
        if conn is None:
            return
        self._conn = None
        with self._connections_lock:
            self._connections.pop(threading.get_ident(), None)
        with suppress(Exception):
            conn.close()

    def close_all_connections(self) -> None:
        """Close every registered thread-local SQLite connection."""
        self._conn = None
        with self._connections_lock:
            connections = list(self._connections.values())
            self._connections.clear()
        for conn in connections:
            with suppress(Exception):
                conn.close()

    def _record_lock_wait(self, wait_ms: float) -> None:
        """Record write-lock acquisition wait time (v7.2 P7 observability)."""
        contended = wait_ms >= 1.0
        warned = wait_ms >= self._lock_wait_warn_ms
        with self._lock_wait_stats_lock:
            s = self._lock_wait_stats
            s["acquire_count"] += 1
            if contended:
                s["contended_count"] += 1
            if warned:
                s["warn_count"] += 1
            s["total_wait_ms"] += wait_ms
            if wait_ms > s["max_wait_ms"]:
                s["max_wait_ms"] = wait_ms
        if warned:
            _logger.warning(
                "write-lock contention",
                extra={"wait_ms": round(wait_ms, 1),
                       "warn_threshold_ms": self._lock_wait_warn_ms},
            )

    def get_lock_wait_stats(self) -> Dict[str, Any]:
        """Return a snapshot of write-lock wait statistics (v7.2 P7)."""
        with self._lock_wait_stats_lock:
            stats = dict(self._lock_wait_stats)
        count = stats["acquire_count"] or 1
        stats["avg_wait_ms"] = round(stats["total_wait_ms"] / count, 2)
        stats["total_wait_ms"] = round(stats["total_wait_ms"], 2)
        stats["max_wait_ms"] = round(stats["max_wait_ms"], 2)
        return stats

    @contextmanager
    def write_transaction(self):
        """Run a SQLite write transaction under the process-local write lock."""
        wait_start = time.monotonic()
        with self._write_lock:
            # v7.2 P7: time spent inside __enter__ is the lock-acquisition wait.
            self._record_lock_wait((time.monotonic() - wait_start) * 1000.0)
            conn = self.get_conn()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

# ============================================================
# Singleton accessor
# ============================================================

_world_state_db: Optional[WorldStateDB] = None


def get_world_state_db(db_path: Optional[str] = None) -> WorldStateDB:
    global _world_state_db
    if _world_state_db is None:
        _world_state_db = WorldStateDB(db_path)
    return _world_state_db


def init_world_state_db(db_path: Optional[str] = None) -> WorldStateDB:
    global _world_state_db
    _world_state_db = WorldStateDB(db_path)
    return _world_state_db


def close_world_state_db() -> None:
    global _world_state_db
    if _world_state_db is not None:
        _world_state_db.close()
        _world_state_db = None
