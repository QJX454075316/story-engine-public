"""
ArcManager — tracks arc progress, links events to arcs, and reports story health.

v4 P9: Integrates ArcStateMachine for semantic state transitions
  - character_arc: CALL_TO_ACTION → CROSSING_THRESHOLD → TRIALS → ABYSS → TRANSFORMATION → ATONEMENT → RETURN
  - mystery_arc:   SEARCHING → FIRST_CLUE → FALSE_LEAD → BREAKTHROUGH → TRUTH_REVEALED → RESOLUTION
  - Falls back to percentage formulas when ArcStateMachine can't determine a transition.
"""

from typing import Dict, List, Optional, Any
from .core.logger import get_logger as _get_logger
_logger = _get_logger("arc_manager")



class ArcManager:
    """Manages arc progress tracking and event-arc linking."""

    def __init__(self, db=None):
        self.db = db
        self._state_machine = None

    @property
    def state_machine(self):
        if self._state_machine is None:
            from .arc_state_machine import ArcStateMachine
            self._state_machine = ArcStateMachine(db=self.db)
        return self._state_machine

    # ================================================================
    # Progress tracking
    # ================================================================

    def update_arc_progress(self, work_id: str, chapter_id: int,
                            state_diffs: Optional[List[dict]] = None,
                            events: Optional[List[dict]] = None) -> Dict[str, float]:
        """
        Update progress for all active arcs. Uses ArcStateMachine for semantic
        state transitions (P9), falls back to percentage formulas.
        Returns {arc_id: new_progress}.
        """
        results: Dict[str, float] = {}
        if not self.db:
            return results

        events = events or []
        sm = self.state_machine

        arcs = self._get_active_arcs(work_id)
        for arc in arcs:
            arc_id = arc["id"]
            arc_type = arc.get("arc_type", "plot_arc")
            level = arc.get("level", "chapter")
            current_state = arc.get("status", "planned")

            # P9: Try semantic state transition via ArcStateMachine
            new_state = sm.evaluate_transition(
                arc_id=arc_id, arc_type=arc_type, events=events,
                current_state=current_state, chapter_id=chapter_id,
            )
            if new_state:
                _logger.info(f"{arc_id}: {current_state} → {new_state} (semantic transition)")
                self.db.update_arc(arc_id, status=new_state)

            # Compute numeric progress (for backward compat / summary)
            new_progress = self._compute_progress(arc, chapter_id, arc_type, level, state_diffs)
            if new_progress != arc.get("current_progress", 0.0):
                try:
                    self.db.update_arc(arc_id, current_progress=new_progress)
                except Exception:
                    pass
            results[arc_id] = new_progress

        return results

    def get_story_progress(self, work_id: str) -> dict:
        """Return progress summary across all arc types, including semantic states (P9)."""
        if not self.db:
            return {}

        progress = {}
        try:
            conn = self.db.get_conn()
            rows = conn.execute(
                "SELECT arc_type, COUNT(*) as total, AVG(current_progress) as avg_progress FROM arc_definitions WHERE work_id = ? AND status != 'paused' GROUP BY arc_type",
                (work_id,),
            ).fetchall()
        except Exception:
            rows = []

        by_type = {}
        for r in rows:
            by_type[r["arc_type"]] = {
                "count": r["total"],
                "average_progress": round(r["avg_progress"] * 100, 1) if r["avg_progress"] else 0.0,
            }
        progress.update(by_type)

        # P9: Add semantic state summaries
        try:
            state_summary = self.state_machine.get_state_summary()
            if state_summary:
                progress["semantic_states"] = state_summary
        except Exception:
            pass

        return progress

    def get_arc_state_summary(self, work_id: str) -> str:
        """Return a concise text summary of semantic arc states for prompt injection (P9)."""
        try:
            state_summary = self.state_machine.get_state_summary()
            if not state_summary:
                return ""
            lines = ["【弧线状态】"]
            for arc_id, desc in state_summary.items():
                # Look up arc title from DB for context
                arc_title = arc_id
                try:
                    conn = self.db.get_conn()
                    row = conn.execute(
                        "SELECT title FROM arc_definitions WHERE id=?", (arc_id,)
                    ).fetchone()
                    if row:
                        arc_title = row["title"]
                except Exception:
                    pass
                lines.append(f"- {arc_title}: {desc}")
            return "\n".join(lines)
        except Exception:
            return ""

    def get_active_mysteries(self, work_id: str) -> List[dict]:
        """Get all active mystery arcs."""
        return self._get_arcs_of_type(work_id, "mystery_arc")

    def get_active_conflicts(self, work_id: str) -> List[dict]:
        """Get all active conflict arcs."""
        return self._get_arcs_of_type(work_id, "conflict_arc")

    # ================================================================
    # P1: Event-triggered character arc milestone advancement
    # ================================================================

    ARC_STAGES = ["refusal_of_call", "crossing_threshold", "trials", "abyss", "transformation", "atonement", "return"]

    MILESTONE_EVENTS = {
        "crossing_threshold": ["goal_update", "emotional_shift", "physical_change"],
        "trials":            ["emotional_shift", "goal_update"],
        "abyss":             ["trauma_event", "emotional_shift"],
        "transformation":    ["growth_milestone", "emotional_shift"],
        "atonement":         ["growth_milestone", "goal_update", "emotional_shift"],
        "return":            ["growth_milestone", "goal_update"],
        # V3.0 extended stages
        "fall":              ["trauma_event", "emotional_shift"],
        "awakening":         ["emotional_shift", "growth_milestone"],
        "struggle":          ["emotional_shift", "goal_update"],
        "rebirth":           ["growth_milestone", "appearance_change"],
        "teaching":          ["emotional_shift", "goal_update"],
        "letting_go":        ["emotional_shift", "relationship_change"],
        "sacrifice":         ["trauma_event", "growth_milestone"],
        "legacy":            ["growth_milestone", "goal_update"],
    }

    # V3.0: CharacterArcEngine lazy-init
    _arc_engine: Any = None

    @property
    def arc_engine(self):
        if self._arc_engine is None:
            from .character.character_arc import CharacterArcEngine
            self._arc_engine = CharacterArcEngine()
        return self._arc_engine

    def init_character_arcs(self, work_id: str, characters: List[dict]) -> int:
        count = 0
        for char in characters:
            char_id = char.get("id", char.get("name", ""))
            char_name = char.get("name", "")
            tier = char.get("tier", "B")
            if not char_id or self.arc_engine.get_arc(char_id):
                continue
            profile = None
            try:
                from .character.character_core import CharacterProfile
                profile = CharacterProfile.from_legacy_character(char) if hasattr(char, 'static') else None
            except Exception:
                pass
            self.arc_engine.create_default_arc(char_id, char_name, tier, profile)
            count += 1
        return count

    def get_character_arc_prompt(self) -> str:
        return self.arc_engine.get_all_arcs_prompt()

    def advance_character_arc_milestones(
        self,
        work_id: str,
        chapter_id: int,
        events: List[dict],
        character_states: dict,
    ) -> Dict[str, str]:
        """
        Check events and advance character arc stages when milestones are met.

        Returns {character_id: new_arc_stage} for characters whose arc advanced.
        """
        if not self.db:
            return {}

        arcs = self._get_arcs_of_type(work_id, "character_arc")
        arc_by_char: Dict[str, dict] = {}
        for a in arcs:
            title = a.get("title", "")
            desc = a.get("description", "")
            for char_id in character_states:
                char_name = character_states[char_id].character_name if hasattr(character_states[char_id], 'character_name') else char_id
                if char_name and (char_name in title or char_name in desc or char_id in title or char_id in desc):
                    arc_by_char[char_id] = a
                    break

        advances: Dict[str, str] = {}
        for char_id, state in character_states.items():
            current_stage = state.arc_stage if hasattr(state, 'arc_stage') else "trials"
            new_stage = self._evaluate_milestone(char_id, current_stage, events, chapter_id)
            if new_stage and new_stage != current_stage:
                state.arc_stage = new_stage
                advances[char_id] = new_stage
                if char_id in arc_by_char:
                    arc = arc_by_char[char_id]
                    stage_idx = self.ARC_STAGES.index(new_stage) if new_stage in self.ARC_STAGES else 0
                    progress = min(1.0, stage_idx / (len(self.ARC_STAGES) - 1))
                    try:
                        self.db.update_arc(arc["id"], current_progress=progress, status="active")
                    except Exception:
                        pass

        # V3.0: also evaluate CharacterArcEngine for V3 arc types
        try:
            v3_advances = self.arc_engine.evaluate_all(chapter_id, events)
            for adv in v3_advances:
                char_name = adv.get("character_id", "")
                if char_name:
                    advances[char_name] = adv.get("new_stage", "")
        except Exception:
            pass

        return advances

    def _evaluate_milestone(
        self,
        char_id: str,
        current_stage: str,
        events: List[dict],
        chapter_id: int,
    ) -> Optional[str]:
        """Evaluate whether events in this chapter trigger an arc stage advancement."""
        stage_order = {s: i for i, s in enumerate(self.ARC_STAGES)}
        current_idx = stage_order.get(current_stage, 2)

        event_types = set()
        for e in events:
            et = e.get("event_type", "") if isinstance(e, dict) else getattr(e, "event_type", "")
            if et:
                event_types.add(et)

        for stage_name, required_events in self.MILESTONE_EVENTS.items():
            target_idx = stage_order.get(stage_name, 0)
            if target_idx <= current_idx:
                continue
            if target_idx > current_idx + 1:
                continue  # advance one stage at a time
            if any(req in event_types for req in required_events):
                return stage_name

        return None

    # ================================================================
    # Event-arc linking
    # ================================================================

    def link_event_to_arcs(self, work_id: str, event_id: str,
                           character_names: Optional[List[str]] = None) -> List[str]:
        """Link a story event to relevant arcs based on character participation."""
        if not self.db:
            return []

        linked_arcs: List[str] = []
        try:
            arcs = self._get_active_arcs(work_id)
            event = self._get_event(work_id, event_id)
            if not event:
                return []

            event_chars = set(character_names or event.get("characters", []))
            event_type = event.get("event_type", "plot")

            for arc in arcs:
                if self._arc_matches_event(arc, event_chars, event_type, event):
                    linked_arcs.append(arc["id"])

            if linked_arcs and event_id:
                self._update_event_arc_ids(work_id, event_id, linked_arcs)
        except Exception:
            pass

        return linked_arcs

    # ================================================================
    # Internal helpers
    # ================================================================

    def _compute_progress(self, arc: dict, chapter_id: int, arc_type: str,
                          level: str, state_diffs: Optional[List[dict]]) -> float:
        """Compute new progress for a single arc."""
        current = arc.get("current_progress", 0.0)
        start_ch = arc.get("start_chapter")
        end_ch = arc.get("end_chapter")
        status = arc.get("status", "planned")

        if status == "completed":
            return 1.0

        if arc_type == "character_arc":
            return self._character_arc_progress(arc, chapter_id, state_diffs)
        elif arc_type == "mystery_arc":
            return self._mystery_arc_progress(arc, state_diffs)
        elif arc_type == "conflict_arc":
            return self._conflict_arc_progress(arc, state_diffs)
        else:
            # plot_arc / relationship_arc: chapter-based linear
            if start_ch and end_ch and end_ch > start_ch:
                span = end_ch - start_ch
                pos = chapter_id - start_ch
                return max(current, min(1.0, pos / span))
            return current + 0.05

    def _character_arc_progress(self, arc: dict, chapter_id: int,
                                state_diffs: Optional[List[dict]]) -> float:
        """Character arc progresses through arc_stage triggers."""
        current = arc.get("current_progress", 0.0)
        stages = ["planned", "active", "trials", "abyss", "transformation", "completed"]
        arc_stage = arc.get("status", "planned")

        if arc_stage in stages:
            idx = stages.index(arc_stage) if arc_stage in stages else 0
            return max(current, min(1.0, idx / (len(stages) - 1)))

        if state_diffs:
            return min(1.0, current + 0.05 * len(state_diffs))
        return current

    def _mystery_arc_progress(self, arc: dict, state_diffs: Optional[List[dict]]) -> float:
        """Mystery arc progresses with reveals."""
        current = arc.get("current_progress", 0.0)
        if state_diffs:
            for d in state_diffs:
                if d.get("type") == "revelation" or "clue" in str(d.get("description", "")).lower():
                    current = min(1.0, current + 0.1)
        return current

    def _conflict_arc_progress(self, arc: dict, state_diffs: Optional[List[dict]]) -> float:
        """Conflict arc progresses as escalation rises."""
        current = arc.get("current_progress", 0.0)
        escalation = arc.get("escalation_level", 1)
        return max(current, min(1.0, escalation / 10.0))

    def _arc_matches_event(self, arc: dict, event_chars: set, event_type: str,
                           event: dict) -> bool:
        """Check if an arc matches a given event."""
        arc_type = arc.get("arc_type", "plot_arc")
        title = arc.get("title", "")
        desc = arc.get("description", "")

        if arc_type == "character_arc" and event_chars:
            for c in event_chars:
                if c and (c in title or c in desc):
                    return True

        if arc_type == "mystery_arc" and event_type in ("revelation", "plot"):
            return True

        if arc_type == "conflict_arc" and event_type in ("conflict", "plot"):
            return True

        if event_chars:
            for c in event_chars:
                if c and (c in title or c in desc):
                    return True

        return False

    def _get_active_arcs(self, work_id: str) -> List[dict]:
        """Get all non-completed, non-paused arcs."""
        if not self.db:
            return []
        try:
            conn = self.db.get_conn()
            rows = conn.execute(
                "SELECT * FROM arc_definitions WHERE work_id = ? AND status NOT IN ('completed', 'paused')",
                (work_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def _get_arcs_of_type(self, work_id: str, arc_type: str) -> List[dict]:
        """Get active arcs of a specific type."""
        if not self.db:
            return []
        try:
            conn = self.db.get_conn()
            rows = conn.execute(
                "SELECT * FROM arc_definitions WHERE work_id = ? AND arc_type = ? AND status NOT IN ('completed', 'paused')",
                (work_id, arc_type),
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def _get_event(self, work_id: str, event_id: str) -> Optional[dict]:
        """Get a single event by ID."""
        if not self.db:
            return None
        try:
            conn = self.db.get_conn()
            row = conn.execute(
                "SELECT * FROM story_events WHERE work_id = ? AND id = ?",
                (work_id, event_id),
            ).fetchone()
            return dict(row) if row else None
        except Exception:
            return None

    def _update_event_arc_ids(self, work_id: str, event_id: str, arc_ids: List[str]) -> None:
        """Update an event's arc_ids field."""
        if not self.db:
            return
        try:
            import json
            # 必须走 write_transaction：裸 conn.commit() 既不受进程内写锁保护，
            # 又会把别的线程正在攒的半截事务提前提交掉。
            with self.db.write_transaction() as conn:
                conn.execute(
                    "UPDATE story_events SET arc_ids = ? WHERE work_id = ? AND id = ?",
                    (json.dumps(arc_ids, ensure_ascii=False), work_id, event_id),
                )
        except Exception as e:
            # 保持防御性——弧线关联失败不该打断主流程——但不能一声不吭
            _logger.warning(f"update event arc_ids failed (event={event_id}): {e}")
