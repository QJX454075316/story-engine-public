"""
Multi-layer Character Memory System - Phase 1 MVP.
5-layer architecture: Short-term, Episodic, Semantic, Procedural, Reflection.

Replaces flat ChromaDB memory with a cognitive-model-inspired hierarchy.
Each layer serves a different function for character continuity and depth.
"""

import os
import json
import uuid
from typing import Dict, List, Optional, Any, Callable
from collections import deque
from datetime import datetime
from dataclasses import dataclass, field
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("character.character_memory_expanded")



# ============================================================
# Data Classes
# ============================================================

@dataclass
class MemoryItem:
    """Unified memory item across all layers."""
    id: str
    character_id: str
    layer: str                      # short_term, episodic, semantic, procedural, reflection
    content: str
    importance: int = 5             # 1-10
    emotional_tag: str = ""         # joy, sadness, anger, fear, surprise, neutral
    context: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "character_id": self.character_id,
            "layer": self.layer, "content": self.content,
            "importance": self.importance, "emotional_tag": self.emotional_tag,
            "context": self.context, "created_at": self.created_at,
        }


def _uid(prefix: str = "") -> str:
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    r = uuid.uuid4().hex[:6]
    return f"{prefix}_{ts}_{r}" if prefix else f"{ts}_{r}"


def _now() -> str:
    return datetime.now().isoformat()


# ============================================================
# Layer 1: Short-Term Memory
# ============================================================

class ShortTermMemory:
    """
    In-memory deque of recent events.
    Limited capacity (~50 items per character).
    Automatically rolls off old items when full.
    """

    def __init__(self, max_items: int = 50):
        self.max_items = max_items
        self._buffers: Dict[str, deque] = {}  # character_id -> deque of MemoryItem

    def _get_buffer(self, character_id: str) -> deque:
        if character_id not in self._buffers:
            self._buffers[character_id] = deque(maxlen=self.max_items)
        return self._buffers[character_id]

    def add(self, character_id: str, content: str,
            importance: int = 5, emotional_tag: str = "",
            context: Optional[dict] = None) -> MemoryItem:
        item = MemoryItem(
            id=_uid("stm"), character_id=character_id, layer="short_term",
            content=content, importance=importance,
            emotional_tag=emotional_tag, context=context or {},
            created_at=_now(),
        )
        self._get_buffer(character_id).append(item)
        return item

    def get_recent(self, character_id: str, n: int = 10) -> List[MemoryItem]:
        buf = self._buffers.get(character_id, deque())
        items = list(buf)
        return items[-n:] if len(items) > n else items

    def get_all(self, character_id: str) -> List[MemoryItem]:
        return list(self._buffers.get(character_id, deque()))

    def get_character_context(self, character_id: str, n: int = 10) -> str:
        items = self.get_recent(character_id, n)
        if not items:
            return ""
        lines = ["[短期记忆 - 最近事件]"]
        for item in items:
            emo = f" [{item.emotional_tag}]" if item.emotional_tag else ""
            lines.append(f"- {item.content}{emo}")
        return "\n".join(lines)

    def clear(self, character_id: str) -> None:
        self._buffers.pop(character_id, None)

    def size(self, character_id: str) -> int:
        return len(self._buffers.get(character_id, deque()))


# ============================================================
# Layer 2: Episodic Memory (wraps existing ChromaDB)
# ============================================================

class EpisodicMemory:
    """
    Wraps the existing ChromaDB MemorySystem for event-level recall.
    Stores specific past events with emotional tags and importance.
    """

    def __init__(self, chroma_memory):
        """
        Args:
            chroma_memory: existing MemorySystem instance from memory.py
        """
        self.chroma = chroma_memory

    def store(self, work_id: str, character_id: str, event_description: str,
              emotional_impact: str = "", importance: int = 5,
              metadata: Optional[dict] = None) -> str:
        meta = {
            "character_id": character_id,
            "emotional_impact": emotional_impact,
            "importance": importance,
            "memory_layer": "episodic",
            **(metadata or {}),
        }
        return self.chroma.add_memory(
            work_id=work_id,
            memory_type=self.chroma.TYPE_CONTEXT,
            content=event_description,
            metadata=meta,
        )

    def retrieve(self, query: str, work_id: str, character_id: str,
                 n: int = 5) -> List[MemoryItem]:
        results = self.chroma.search(
            query=query, work_id=work_id,
            memory_types=[self.chroma.TYPE_CONTEXT],
            n_results=n,
        )
        items = []
        for r in results:
            meta = r.get("metadata", {})
            if meta.get("character_id") == character_id or not meta.get("character_id"):
                items.append(MemoryItem(
                    id=r["id"], character_id=character_id, layer="episodic",
                    content=r["content"],
                    importance=meta.get("importance", 5),
                    emotional_tag=meta.get("emotional_impact", ""),
                    context=meta, created_at=meta.get("created_at", ""),
                ))
        return items

    def retrieve_by_emotion(self, work_id: str, character_id: str,
                            emotion: str, n: int = 5) -> List[MemoryItem]:
        all_memories = self.chroma.list_memories(
            work_id=work_id, memory_type=self.chroma.TYPE_CONTEXT,
        )
        items = []
        for m in all_memories:
            meta = m.get("metadata", {})
            if (meta.get("character_id") == character_id and
                    meta.get("emotional_impact") == emotion):
                items.append(MemoryItem(
                    id=m["id"], character_id=character_id, layer="episodic",
                    content=m["content"],
                    importance=meta.get("importance", 5),
                    emotional_tag=emotion, context=meta,
                    created_at=meta.get("created_at", ""),
                ))
        items.sort(key=lambda x: x.importance, reverse=True)
        return items[:n]

    def retrieve_by_importance(self, work_id: str, character_id: str,
                               min_importance: int = 7, n: int = 5) -> List[MemoryItem]:
        all_memories = self.chroma.list_memories(
            work_id=work_id, memory_type=self.chroma.TYPE_CONTEXT,
        )
        items = []
        for m in all_memories:
            meta = m.get("metadata", {})
            imp = meta.get("importance", 5)
            if (meta.get("character_id") == character_id and imp >= min_importance):
                items.append(MemoryItem(
                    id=m["id"], character_id=character_id, layer="episodic",
                    content=m["content"], importance=imp,
                    emotional_tag=meta.get("emotional_impact", ""),
                    context=meta, created_at=meta.get("created_at", ""),
                ))
        items.sort(key=lambda x: x.importance, reverse=True)
        return items[:n]


# ============================================================
# Layer 3: Semantic Memory (SQLite-backed facts)
# ============================================================

class SemanticMemory:
    """
    SQLite-backed storage for extracted facts, relationship knowledge,
    and character self-knowledge.
    """

    def __init__(self, db):
        """
        Args:
            db: WorldStateDB instance
        """
        self.db = db

    def store_fact(self, work_id: str, character_id: str, fact: str,
                   category: str = "general", confidence: float = 1.0) -> str:
        return self.db.add_memory_item(
            work_id=work_id, character_id=character_id, layer="semantic",
            content=fact, importance=5,
            metadata={"category": category, "confidence": confidence},
        )

    def retrieve_facts(self, work_id: str, character_id: str,
                       category: Optional[str] = None) -> List[MemoryItem]:
        rows = self.db.get_memory_items(
            work_id=work_id, character_id=character_id, layer="semantic",
        )
        items = []
        for r in rows:
            meta = json.loads(r.get("metadata", "{}")) if isinstance(r.get("metadata"), str) else r.get("metadata", {})
            if category and meta.get("category") != category:
                continue
            items.append(MemoryItem(
                id=r["id"], character_id=character_id, layer="semantic",
                content=r["content"], importance=r.get("importance", 5),
                context=meta, created_at=r.get("created_at", ""),
            ))
        return items

    def store_relationship_change(self, work_id: str, character_id: str,
                                   target_name: str, delta: int) -> None:
        fact = f"与 {target_name} 的关系变化: {delta:+d}"
        self.store_fact(work_id, character_id, fact, category="relationship")

    def get_relationship_summary(self, work_id: str, character_id: str) -> str:
        facts = self.retrieve_facts(work_id, character_id, category="relationship")
        if not facts:
            return ""
        lines = ["[关系知识]"]
        for f in facts[-10:]:
            lines.append(f"- {f.content}")
        return "\n".join(lines)

    def get_self_knowledge(self, work_id: str, character_id: str) -> str:
        facts = self.retrieve_facts(work_id, character_id, category="self")
        if not facts:
            return ""
        lines = ["[自我认知]"]
        for f in facts[-10:]:
            lines.append(f"- {f.content}")
        return "\n".join(lines)


# ============================================================
# Layer 4: Procedural Memory
# ============================================================

class ProceduralMemory:
    """
    Stores learned behavior patterns: context -> action -> outcome triples.
    Used to suggest character-consistent actions in similar situations.
    """

    def __init__(self):
        self._patterns: Dict[str, List[dict]] = {}  # character_id -> list of patterns

    def record_action_outcome(self, character_id: str, context: str,
                               action: str, outcome: str) -> None:
        if character_id not in self._patterns:
            self._patterns[character_id] = []
        self._patterns[character_id].append({
            "context": context[:300],
            "action": action,
            "outcome": outcome,
            "recorded_at": _now(),
        })
        # Keep only last 50 patterns per character
        if len(self._patterns[character_id]) > 50:
            self._patterns[character_id] = self._patterns[character_id][-50:]

    def suggest_action(self, character_id: str, current_context: str) -> Optional[str]:
        """Simple keyword-overlap based pattern matching."""
        patterns = self._patterns.get(character_id, [])
        if not patterns:
            return None

        ctx_words = set(current_context[:200])
        best_match = None
        best_score = 0

        for p in patterns[-20:]:
            p_words = set(p["context"][:200])
            if not p_words:
                continue
            overlap = len(ctx_words & p_words) / len(p_words)
            if overlap > best_score and p["outcome"]:
                # Prefer positive outcomes
                score = overlap + (0.1 if "成功" in p["outcome"] or "好" in p["outcome"] else 0)
                if score > best_score:
                    best_score = score
                    best_match = p

        if best_match and best_score > 0.2:
            return best_match["action"]
        return None

    def get_behavioral_patterns(self, character_id: str) -> List[dict]:
        return self._patterns.get(character_id, [])


# ============================================================
# Layer 5: Reflection Memory
# ============================================================

class ReflectionMemory:
    """
    LLM-generated higher-level insights about character development.
    Periodic consolidation that produces summaries and growth tracking.
    """

    def __init__(self, llm_fn, episodic: EpisodicMemory):
        """
        Args:
            llm_fn: callable(system_prompt, user_prompt) -> str
            episodic: EpisodicMemory instance
        """
        self.llm_fn = llm_fn
        self.episodic = episodic
        self._reflections: Dict[str, List[MemoryItem]] = {}  # character_id -> reflections

    def generate_reflection(self, work_id: str, character_id: str,
                            character_profile: str = "",
                            recent_events: Optional[List[str]] = None) -> Optional[MemoryItem]:
        """Use LLM to generate a reflection on recent character experiences."""
        if not self.llm_fn:
            return None

        events_text = "\n".join(f"- {e}" for e in (recent_events or []))
        if not events_text.strip():
            return None

        system = "你是角色成长分析师。基于角色的近期经历，以角色的视角进行反思。用中文，2-3句话。"
        user = f"""角色信息：{character_profile or '小说角色'}

近期经历：
{events_text}

请以角色的第一人称视角写一段反思（2-3句话），描述：
1. 从这些经历中学到了什么
2. 情绪或性格上有什么变化
3. 接下来想要做什么"""

        try:
            response = self.llm_fn(system, user)
            response = response.strip()[:500]

            item = MemoryItem(
                id=_uid("ref"), character_id=character_id, layer="reflection",
                content=response, importance=7,
                context={"events": recent_events or []},
                created_at=_now(),
            )

            if character_id not in self._reflections:
                self._reflections[character_id] = []
            self._reflections[character_id].append(item)
            # Keep last 20
            if len(self._reflections[character_id]) > 20:
                self._reflections[character_id] = self._reflections[character_id][-20:]

            return item
        except Exception as e:
            _logger.error(f"LLM reflection failed: {e}")
            return None

    def get_recent_reflections(self, character_id: str, n: int = 3) -> List[MemoryItem]:
        items = self._reflections.get(character_id, [])
        return items[-n:] if len(items) > n else items

    def get_character_growth_summary(self, character_id: str) -> str:
        items = self._reflections.get(character_id, [])
        if not items:
            return ""
        lines = ["[角色成长轨迹]"]
        for item in items[-5:]:
            lines.append(f"- {item.content}")
        return "\n".join(lines)


# ============================================================
# Character Memory Manager (Orchestrates all 5 layers)
# ============================================================

class CharacterMemoryManager:
    """
    Orchestrates all 5 memory layers for a single work.
    Main entry point for storing and retrieving character context.
    """

    def __init__(self, work_id: str, db, chroma_memory, llm_fn=None):
        """
        Args:
            work_id: current work ID
            db: WorldStateDB instance
            chroma_memory: existing MemorySystem instance (from memory.py)
            llm_fn: optional callable(system, user) -> str for reflection generation
        """
        self.work_id = work_id
        self.db = db
        self.short_term = ShortTermMemory()
        self.episodic = EpisodicMemory(chroma_memory)
        self.semantic = SemanticMemory(db)
        self.procedural = ProceduralMemory()
        self.reflection = ReflectionMemory(llm_fn, self.episodic)
        self.persist_procedural = False  # V3.2: L3 on-demand
        self.reflection_interval = 5     # V3.2: L4 every 5 chapters
        self._chapters_since_reflection = 0

    # ================================================================
    # Adding experiences
    # ================================================================

    def add_experience(self, character_id: str, chapter_id: str,
                       scene_description: str, event_summary: str,
                       emotional_impact: str = "", importance: int = 5) -> List[MemoryItem]:
        """V4.0: Store experience with event-gated L3/L4."""
        items: List[MemoryItem] = []
        gate = self.event_gated_classify(importance)  # V4.0

        # Short-term: the immediate event
        stm = self.short_term.add(
            character_id=character_id, content=event_summary,
            importance=importance, emotional_tag=emotional_impact,
            context={"chapter_id": chapter_id},
        )
        items.append(stm)

        # Episodic: full scene description
        self.episodic.store(
            work_id=self.work_id, character_id=character_id,
            event_description=scene_description,
            emotional_impact=emotional_impact, importance=importance,
            metadata={"chapter_id": chapter_id},
        )

        # Semantic: extract key facts (simple heuristic for MVP)
        if importance >= 7:
            self.semantic.store_fact(
                work_id=self.work_id, character_id=character_id,
                fact=event_summary, category="key_event",
            )

        return items

    def add_dialogue_exchange(self, character_id: str, other_character: str,
                               topic: str, emotional_tone: str,
                               outcome: str = "") -> None:
        """Record a dialogue exchange for procedural memory."""
        context = f"与{other_character}对话，话题：{topic}"
        action = f"表达了{'积极' if 'positive' in emotional_tone else '消极'}情绪"
        self.procedural.record_action_outcome(
            character_id=character_id, context=context,
            action=action, outcome=outcome or "完成对话",
        )

    # ================================================================
    # Retrieving context
    # ================================================================

    def get_character_context(self, character_id: str, query: str = "",
                              include_layers: Optional[List[str]] = None) -> str:
        """Assemble character context from all memory layers into a formatted string."""
        layers = include_layers or ["short_term", "episodic", "semantic", "reflection"]
        sections = []

        if "short_term" in layers:
            ctx = self.short_term.get_character_context(character_id, n=10)
            if ctx:
                sections.append(ctx)

        if "episodic" in layers and query:
            items = self.episodic.retrieve(
                query=query, work_id=self.work_id,
                character_id=character_id, n=5,
            )
            if items:
                lines = ["[情景记忆 - 相关事件]"]
                for item in items:
                    emo = f" [{item.emotional_tag}]" if item.emotional_tag else ""
                    lines.append(f"- {item.content}{emo}")
                sections.append("\n".join(lines))

        if "semantic" in layers:
            rel = self.semantic.get_relationship_summary(self.work_id, character_id)
            if rel:
                sections.append(rel)
            sk = self.semantic.get_self_knowledge(self.work_id, character_id)
            if sk:
                sections.append(sk)

        if "reflection" in layers:
            growth = self.reflection.get_character_growth_summary(character_id)
            if growth:
                sections.append(growth)

        return "\n\n".join(sections)

    def get_character_context_structured(self, character_id: str,
                                          query: str = "") -> Dict[str, List[MemoryItem]]:
        """Return structured memory across layers for programmatic use."""
        result: Dict[str, List[MemoryItem]] = {}

        result["short_term"] = self.short_term.get_recent(character_id, n=10)

        if query:
            result["episodic"] = self.episodic.retrieve(
                query=query, work_id=self.work_id, character_id=character_id, n=5,
            )

        result["semantic"] = self.semantic.retrieve_facts(self.work_id, character_id)
        result["reflection"] = self.reflection.get_recent_reflections(character_id, n=3)

        return result

    def search_all_layers(self, query: str, character_id: str) -> Dict[str, List[MemoryItem]]:
        """Search across all memory layers for a query."""
        return self.get_character_context_structured(character_id, query)

    # ================================================================
    # Consolidation & maintenance
    # ================================================================

    def consolidate(self) -> dict:
        """V3.2: Consolidate STM→L1/L2. L3 on-demand, L4 throttled."""
        stats = {"short_term_items": 0, "episodic_stored": 0, "semantic_stored": 0,
                 "procedural_skipped": 0, "reflection_skipped": 0}

        for character_id, buf in list(self.short_term._buffers.items()):
            items = list(buf)
            stats["short_term_items"] += len(items)

            for item in items:
                if item.importance >= 6:
                    self.episodic.store(work_id=self.work_id, character_id=character_id,
                                        event_description=item.content,
                                        emotional_impact=item.emotional_tag,
                                        importance=item.importance)
                    stats["episodic_stored"] += 1
                if item.importance >= 7:
                    self.semantic.store_fact(work_id=self.work_id, character_id=character_id,
                                             fact=item.content, category="consolidated")
                    stats["semantic_stored"] += 1

        # V3.2: L3 Procedural — on-demand only, skip persistence
        stats["procedural_skipped"] = 1 if not self.persist_procedural else 0

        # V3.2: L4 Reflection — throttle to every N chapters
        self._chapters_since_reflection += 1
        if self._chapters_since_reflection < self.reflection_interval:
            stats["reflection_skipped"] = 1

        return stats

    def reflect_all(self, active_character_ids: List[str],
                    character_profiles: Optional[Dict[str, str]] = None) -> List[MemoryItem]:
        """V3.2: Generate reflections, throttled to every N chapters."""
        self._chapters_since_reflection += 1
        if self._chapters_since_reflection < self.reflection_interval:
            return []
        self._chapters_since_reflection = 0

        results = []
        profiles = character_profiles or {}
        for char_id in active_character_ids:
            recent = self.short_term.get_recent(char_id, n=15)
            if not recent:
                continue
            events = [item.content for item in recent]
            profile = profiles.get(char_id, "")
            ref = self.reflection.generate_reflection(
                work_id=self.work_id, character_id=char_id,
                character_profile=profile, recent_events=events)
            if ref:
                results.append(ref)
        return results

    # ================================================================
    # Memory stats & maintenance
    # ================================================================

    def get_memory_stats(self, character_id: str) -> dict:
        return {
            "character_id": character_id,
            "short_term_count": self.short_term.size(character_id),
            "procedural_patterns": len(self.procedural.get_behavioral_patterns(character_id)),
            "reflection_count": len(self.reflection.get_recent_reflections(character_id, n=100)),
        }

    def get_all_stats(self) -> dict:
        """Get stats for all characters in this work."""
        chars = set()
        chars.update(self.short_term._buffers.keys())
        chars.update(self.procedural._patterns.keys())
        chars.update(self.reflection._reflections.keys())
        return {c: self.get_memory_stats(c) for c in chars}

    def prune_old_memories(self, character_id: str, max_short_term: int = 50) -> int:
        """Prune old short-term memories for a character. Returns count removed."""
        removed = 0
        buf = self.short_term._buffers.get(character_id)
        if buf and len(buf) > max_short_term:
            removed = len(buf) - max_short_term
            self.short_term._buffers[character_id] = deque(
                list(buf)[-max_short_term:], maxlen=max_short_term
            )
        return removed

    # V4.0: event-gated L3/L4 triggering
    def event_gated_classify(self, importance: int) -> str:
        """Classify events for memory depth: L0-L2 for normal, +L3 for major, +L4 for pivotal."""
        if importance >= 9: return "pivotal"    # L0-L4: full depth
        if importance >= 7: return "major"      # L0-L3: procedural too

        return "normal"                          # L0-L2: core only
