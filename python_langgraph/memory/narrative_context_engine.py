"""
Narrative Context Engine - Phase 1 MVP.
Smart context assembly with priority scoring, budget allocation, and compression.

Replaces simple string concatenation in ContextBuilder with a budget-aware
system that prioritizes the most relevant information for each query.
"""

import json
from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass, field
from datetime import datetime


# ============================================================
# Data Classes
# ============================================================

@dataclass
class ContextSection:
    """A section of context with priority and token estimate."""
    name: str                # "world_state", "character_states", "plot_status", etc.
    content: str
    priority: int = 2        # 0=critical, 1=high, 2=normal, 3=background, 4=trim_first
    estimated_tokens: int = 0
    source: str = ""         # where this section came from

    def to_dict(self) -> dict:
        return {
            "name": self.name, "priority": self.priority,
            "estimated_tokens": self.estimated_tokens, "source": self.source,
            "content_preview": self.content[:200] + "..." if len(self.content) > 200 else self.content,
        }


@dataclass
class OptimizedContext:
    """Result of context optimization. Also carries legacy WritingContext-compatible fields."""
    sections: List[ContextSection]
    total_estimated_tokens: int
    budget: int
    compression_ratio: float
    excluded_sections: List[str] = field(default_factory=list)
    truncated_sections: List[str] = field(default_factory=list)
    priority_distribution: Dict[str, int] = field(default_factory=dict)

    # Legacy WritingContext-compatible fields (for WriterAgent / Orchestrator compat)
    work_id: str = ""
    novel_title: str = ""
    novel_genre: str = ""
    character_states: str = ""
    plot_context: str = ""
    world_constraints: str = ""
    timeline_context: str = ""
    memory_context: str = ""
    recent_chapters: str = ""
    current_chapter_title: str = ""
    current_chapter_excerpt: str = ""
    style_guide: str = ""
    tension_target: int = 50
    chapter_outline: str = ""
    chapter_key_events: str = ""
    chapter_characters: str = ""
    behavior_constraints: str = ""
    canon_context: str = ""
    character_cards: str = ""
    user_request: str = ""

    def to_dict(self) -> dict:
        return {
            "total_estimated_tokens": self.total_estimated_tokens,
            "budget": self.budget,
            "compression_ratio": self.compression_ratio,
            "excluded_sections": self.excluded_sections,
            "truncated_sections": self.truncated_sections,
            "priority_distribution": self.priority_distribution,
            "section_count": len(self.sections),
        }

    def to_prompt_string(self) -> str:
        """Convert to a single string for use in LLM prompts."""
        parts = []
        for section in sorted(self.sections, key=lambda s: s.priority):
            if section.content.strip():
                parts.append(f"【{section.name}】\n{section.content}")
        return "\n\n".join(parts)

    def to_prompt(self) -> str:
        """Legacy compat: same as to_prompt_string()."""
        return self.to_prompt_string()


# ============================================================
# Narrative Context Engine
# ============================================================

class NarrativeContextEngine:
    """
    Smart context assembly engine.
    Gathers, scores, prioritizes, compresses, and assembles context
    from all sources within a token budget.
    """

    # Priority definitions for section types
    SECTION_PRIORITIES = {
        "user_request": 0,         # critical - what the user asked for
        "chapter_content": 0,      # critical - current chapter being written
        "active_chapter": 0,       # critical
        "scene_plan": 0,           # critical - planned scenes for this chapter
        "plot_current": 1,         # high - current plot status
        "arc_progress": 1,         # high - arc progress summary
        "arc_state": 1,            # v4 P9 - semantic arc states
        "character_knowledge": 1,  # v4 P8 - per-character known facts
        "active_suspense": 1,      # v4 P12 - due/overdue suspense items
        "character_focus": 1,      # high - characters in focus
        "world_rules": 1,          # high - relevant world rules
        "recent_events": 1,        # high - recent story events
        "character_states": 2,     # normal - all character states
        "world_state": 2,          # normal - world state
        "timeline": 2,             # normal - timeline events
        "active_mysteries": 2,     # normal - unsolved mysteries
        "active_conflicts": 2,     # normal - active conflicts
        "plot_background": 2,      # normal - background plot arcs
        "character_background": 3, # background - non-focus characters
        "memory_context": 3,       # background - retrieved memories
        "fact_graph": 3,           # v4 P11 - story fact graph sub-network
        "full_outline": 3,         # background - complete outline
        "full_worldview": 4,       # trim_first - full world setting
        "full_roles": 4,           # trim_first - full character list
        "raw_timeline": 4,         # trim_first - raw timeline data
    }

    def __init__(self, db, memory_mgr=None, planner=None, llm_fn=None,
                 context_compressor=None,
                 context_scorer=None, token_allocator=None):
        """
        Args:
            db: WorldStateDB instance
            memory_mgr: CharacterMemoryManager instance (optional)
            planner: HierarchicalPlanner instance (optional)
            llm_fn: optional callable(system, user) -> str for summarization
            context_compressor: ContextCompressor instance (v6 P10, optional)
            context_scorer: ContextScorer instance (v5, optional) — same-tier
                secondary sort key; when None, falls back to pure priority sort.
            token_allocator: DynamicTokenAllocator instance (v5, optional) —
                category-based budget; when None, falls back to single-pool budget.
        """
        self.db = db
        self.memory_mgr = memory_mgr
        self.planner = planner
        self.llm_fn = llm_fn
        self.context_compressor = context_compressor
        # v5 Context OS wiring (all optional, None => legacy behavior)
        self.context_scorer = context_scorer
        self.token_allocator = token_allocator

    # ================================================================
    # Main assembly methods
    # ================================================================

    def build(self, work_id: str, query: str = "",
              focus_characters: Optional[List[str]] = None,
              current_chapter_content: str = "",
              user_request: str = "",
              budget: int = 8000) -> OptimizedContext:
        """Build optimized context for any query type."""
        sections: List[ContextSection] = []

        # Critical sections
        if user_request:
            sections.append(self._make_section("user_request", user_request, 0))

        if current_chapter_content:
            sections.append(self._make_section("chapter_content",
                             current_chapter_content[:3000], 0))

        # Gather from all sources
        sections.extend(self._gather_world_sections(work_id))
        sections.extend(self._gather_character_sections(work_id, focus_characters or []))
        sections.extend(self._gather_plot_sections(work_id))
        sections.extend(self._gather_chapter_sections(work_id))
        sections.extend(self._gather_memory_sections(work_id, query))

        # Score relevance based on query
        if query:
            for section in sections:
                section.priority = self._adjust_priority(section, query)

        # Allocate budget and compress
        return self._allocate_budget(sections, budget)

    def build_for_chapter_writing(self, work_id: str,
                                   chapter_plan: Optional[dict] = None,
                                   user_request: str = "",
                                   budget: int = 8000,
                                   behavior_constraints: str = "",
                                   state_snapshots: str = "",
                                   relationship_context: str = "",
                                   timeline_context: str = "",
                                   # Legacy WritingContext-compatible params
                                   novel_title: str = "",
                                   novel_genre: str = "其他",
                                   tension_target: int = 50,
                                   current_chapter_title: str = "",
                                   current_chapter_excerpt: str = "",
                                   chapter_outline: str = "",
                                   chapter_key_events: str = "",
                                   chapter_characters: str = "",
                                   character_states: str = "",
                                   recent_chapters: str = "",
                                   memory_context: str = "",
                                   style_guide: str = "",
                                   plot_context: str = "",
                                   world_constraints: str = "",
                                   # Story Engine upgrade params
                                   scenes: Optional[List[dict]] = None,
                                   arc_progress: Optional[dict] = None,
                                   arc_summary: str = "",
                                   plot_arc_context: str = "",
                                   conflict_context: str = "",
                                   # V6 Simplified: only 8 key blocks
                                   story_graph_context: str = "",
                                   working_memory_context: str = "",
                                   chapter_goal_context: str = "",
                                   character_mind_context: str = "",
                                   world_sim_context: str = "",
                                   volume_bp_context: str = "",
                                   volume_context: str = "",
                                   director_ctx: str = "",
                                   quest_context: str = "",
                                   # v5 Context OS: chapter type drives category budget
                                   chapter_type: str = "default",
                                   # OPT-02: genre plugin constraint block (P0, non-droppable)
                                   genre_context: str = "",
                                   # F1: Canon 既定事实（权威度 既定事实 > 大纲 > 近文）
                                   canon_context: str = "",
                                   # F4: 出场角色静态硬卡（性别/外貌/能力边界）
                                   character_cards: str = "",
                                   ) -> OptimizedContext:
        """V6: Build context with max 8 key blocks for WriterAgent."""
        sections: List[ContextSection] = []

        # OPT-02: genre constraints are P0 so token compression can never drop them.
        # This guarantees the detected genre binds to the writer's context.
        if genre_context:
            sections.append(self._make_section("题材约束 — 必须严格遵守", genre_context, 0))

        # P0: Core (5 blocks)
        if story_graph_context:
            sections.append(self._make_section("叙事图", story_graph_context, 0))
        if working_memory_context:
            sections.append(self._make_section("工作记忆", working_memory_context, 0))
        if chapter_goal_context:
            sections.append(self._make_section("章节目标", chapter_goal_context, 0))
        if character_mind_context:
            sections.append(self._make_section("角色心智", character_mind_context, 0))
        if world_sim_context:
            sections.append(self._make_section("世界状态", world_sim_context, 1))

        # P1: Supplemental (3 blocks)
        if volume_bp_context:
            sections.append(self._make_section("卷结构", volume_bp_context, 1))
        if volume_context:
            sections.append(self._make_section("卷信息", volume_context, 1))

        # Legacy: still accepted for backward compat
        if novel_title:
            info_parts = [f"书名: {novel_title}", f"类型: {novel_genre}"]
            sections.append(self._make_section("作品信息", "\n".join(info_parts), 0))

        if user_request:
            sections.append(self._make_section("用户请求", user_request, 0))

        # Scene plan (critical — guides writing structure)
        if scenes:
            scene_text = self._format_scenes(scenes)
            sections.append(self._make_section("场景计划 — 必须按顺序写作", scene_text, 0))

        # Arc progress summary (high priority)
        if arc_progress:
            arc_text = self._format_arc_progress(arc_progress)
            sections.append(self._make_section("弧线进度", arc_text, 1))
        elif arc_summary:
            sections.append(self._make_section("arc_progress", arc_summary, 1))

        # Character behavior constraints (high priority — guides writing)
        if behavior_constraints:
            sections.append(self._make_section("角色行为约束 — 必须严格遵守", behavior_constraints, 0))

        # Character state snapshots (high priority — current state matters)
        if state_snapshots:
            sections.append(self._make_section("角色状态快照", state_snapshots, 1))

        # Timeline (high priority — events must follow chronological order)
        if timeline_context:
            sections.append(self._make_section("时间线 — 必须与时间顺序一致", timeline_context, 1))

        # Character relationships (normal priority)
        if relationship_context:
            sections.append(self._make_section("角色关系", relationship_context, 2))

        # Plot: current arcs and next beats (high priority)
        if self.planner:
            active = self.planner.get_active_arcs(work_id)
            chapter_arcs = [a for a in active if a["level"] == "chapter"]
            if chapter_arcs:
                ca = chapter_arcs[0]
                sections.append(self._make_section(
                    "plot_current",
                    f"当前章节: {ca['title']}\n{ca.get('description', '')[:500]}",
                    1,
                ))
                beats = self.planner.plan_scene_beats(ca["id"])
                if beats:
                    beats_text = "\n".join(
                        f"{i+1}. [{b.beat_type}] {b.description}"
                        for i, b in enumerate(beats)
                    )
                    sections.append(self._make_section("scene_beats", beats_text, 0))

        if chapter_plan:
            sections.append(self._make_section(
                "chapter_plan",
                f"标题: {chapter_plan.get('title', '')}\n{chapter_plan.get('description', '')[:500]}",
                0,
            ))

        # World state (high priority — rules matter for writing)
        sections.extend(self._gather_world_sections(work_id))

        # Legacy content sections (injected from caller)
        # F3 大纲降权：既定事实 > 大纲；已发生事件不得重演
        if chapter_outline:
            sections.append(self._make_section(
                "本章大纲",
                chapter_outline
                + "\n（在不与既定事实矛盾的前提下遵循本大纲；"
                "大纲中已发生的事件不得重演，直接推进其后果。）",
                0,
            ))
        if canon_context:
            sections.append(self._make_section(
                "既定事实 — 不得矛盾、不得当作新信息重复揭示", canon_context, 0
            ))
        if character_cards:
            sections.append(self._make_section(
                "出场角色硬设定 — 性别与外貌不得改变", character_cards, 0
            ))
        if chapter_key_events:
            sections.append(self._make_section("关键事件", chapter_key_events, 1))
        if chapter_characters:
            sections.append(self._make_section("出场角色 — 必须使用已设定角色", chapter_characters, 0))
        if character_states:
            sections.append(self._make_section("已设定角色 — 必须使用以下角色，严禁自创新角色", character_states, 0))
        # V3.2: plot arc / conflict / foreshadow
        # V3.2 sections absorbed into StoryGraph
        if quest_context:
            sections.append(self._make_section("活跃任务", quest_context, 1))
        if plot_context:
            sections.append(self._make_section("剧情节点", plot_context, 1))
        if world_constraints:
            sections.append(self._make_section("世界观约束 — 必须严格遵守以下世界设定", world_constraints, 0))
        if recent_chapters:
            sections.append(self._make_section("最近章节", recent_chapters, 2))
        if memory_context:
            sections.append(self._make_section("历史记忆", memory_context, 3))

        # v6 P10: Three-tier compressed context (episode summaries + arc summaries + story bible)
        if self.context_compressor and recent_chapters:
            try:
                compressed = self.context_compressor.get_context(
                    chapter_id=chapter_plan.get("chapter_id", 0) if chapter_plan else 0,
                    recent_chapters_text=recent_chapters,
                )
                if compressed.strip():
                    sections.append(self._make_section("压缩上下文 (三级压缩)", compressed, 1))
            except Exception:
                pass

        if style_guide:
            sections.append(self._make_section("文风要求", style_guide, 3))
        if current_chapter_excerpt:
            sections.append(self._make_section("当前章节原文", current_chapter_excerpt, 2))

        # 张力目标
        sections.append(self._make_section("张力目标", f"{tension_target}/100", 3))

        # Canon OS owns reader questions; legacy DB suspense is fallback only.
        try:
            current_ch = chapter_plan.get("chapter_order", 0) if chapter_plan else 1
            work_path = (chapter_plan or {}).get("work_path") or (chapter_plan or {}).get("project_path") or ""
            if work_path:
                from ..world.canon_os import CanonOS
                canon = CanonOS.load(work_path)
                plan = canon.build_plan(current_ch)
                lines = []
                if plan.reader_question_focus:
                    lines.append("【读者问题管理】")
                    for item in plan.reader_question_focus:
                        lines.append(f"- {item['question']}")
                suspense_text = "\n".join(lines)
            else:
                from ..world.suspense_engine import SuspenseEngine
                se = SuspenseEngine(db=self.db)
                se.load_from_db(work_id)
                suspense_text = se.build_suspense_reminder(current_ch)
            if suspense_text:
                sections.append(self._make_section("active_suspense", suspense_text, 1))
        except Exception:
            pass

        # v4 P11: Fact graph sub-network for current chapter
        try:
            from .fact_graph import FactGraph
            fg = FactGraph(db=self.db)
            fg.load_from_db(work_id)
            focus_char = (chapter_characters or "").split(",")[0].strip() if chapter_characters else ""
            graph_text = fg.to_prompt(focus_char, max_nodes=15)
            if fg.get_node_count() > 0:
                sections.append(self._make_section("fact_graph", graph_text, 3))
        except Exception:
            pass

        # Character states (from old system, lower priority)
        chars = self._get_active_character_names(work_id)
        sections.extend(self._gather_character_sections(work_id, chars))
        sections.extend(self._gather_chapter_sections(work_id))
        sections.extend(self._gather_memory_sections(work_id, ""))

        sections = self._dedupe_sections(sections)

        # v5 Context OS: pick budget strategy by whether allocator is wired.
        # When token_allocator is None, falls back to legacy single-pool budget,
        # preserving 100% of prior behavior (safe rollback point).
        current_chapter = (chapter_plan or {}).get("chapter_order", 1) or 1
        plot_stage = {"objective": chapter_outline or ""}
        if self.token_allocator is not None:
            result = self._allocate_budget_by_category(
                sections, budget, chapter_type, current_chapter, plot_stage
            )
        else:
            result = self._allocate_budget(sections, budget, current_chapter, plot_stage)

        # Attach legacy fields for WriterAgent compat
        result.work_id = work_id
        result.novel_title = novel_title
        result.novel_genre = novel_genre
        result.tension_target = tension_target
        result.current_chapter_title = current_chapter_title
        result.current_chapter_excerpt = current_chapter_excerpt
        result.chapter_outline = chapter_outline
        result.chapter_key_events = chapter_key_events
        result.chapter_characters = chapter_characters
        result.character_states = character_states
        result.recent_chapters = recent_chapters
        result.memory_context = memory_context
        result.style_guide = style_guide
        result.plot_context = plot_context
        result.world_constraints = world_constraints
        result.behavior_constraints = behavior_constraints
        result.timeline_context = timeline_context
        result.canon_context = canon_context
        result.character_cards = character_cards
        result.user_request = user_request

        return result

    def _dedupe_sections(self, sections: List[ContextSection]) -> List[ContextSection]:
        """Remove duplicate context sections while keeping the strongest priority."""
        deduped: Dict[tuple, ContextSection] = {}
        order: List[tuple] = []
        for section in sections:
            content = (section.content or "").strip()
            key = (section.name, content)
            if key not in deduped:
                deduped[key] = section
                order.append(key)
                continue
            if section.priority < deduped[key].priority:
                deduped[key] = section
        return [deduped[key] for key in order]

    def build_for_decision(self, work_id: str, focus_character_id: str,
                            budget: int = 2000) -> OptimizedContext:
        """Build compact context for character decision-making."""
        sections: List[ContextSection] = []

        # Character state (critical for decisions)
        if self.memory_mgr:
            ctx = self.memory_mgr.get_character_context(focus_character_id)
            if ctx:
                sections.append(self._make_section("character_state", ctx, 0))

        # Recent events (high priority)
        sections.extend(self._gather_chapter_sections(work_id))
        sections.extend(self._gather_world_sections(work_id))

        return self._allocate_budget(sections, budget)

    # ================================================================
    # Section gatherers (internal)
    # ================================================================

    def _gather_world_sections(self, work_id: str) -> List[ContextSection]:
        sections = []
        summary = self.db.get_world_summary(work_id)

        # Entities summary
        chars = summary.get("character_names", [])
        factions = summary.get("faction_names", [])
        locations = summary.get("location_names", [])

        if chars or factions or locations:
            parts = []
            if chars:
                parts.append(f"角色({len(chars)}): {', '.join(chars[:15])}")
            if factions:
                parts.append(f"阵营: {', '.join(factions[:10])}")
            if locations:
                parts.append(f"地点: {', '.join(locations[:10])}")
            sections.append(self._make_section("world_summary", "\n".join(parts), 2))

        # World entities detail (background, trim first)
        entities = self.db.get_all_entities(work_id)
        if entities:
            detail_parts = []
            for e in entities:
                props = e.properties
                props_str = ", ".join(f"{k}={v}" for k, v in list(props.items())[:5])
                detail_parts.append(f"- [{e.entity_type}] {e.name}: {props_str}")
            sections.append(self._make_section("world_entities", "\n".join(detail_parts), 4))

        return sections

    def _gather_character_sections(self, work_id: str,
                                    focus_characters: List[str]) -> List[ContextSection]:
        sections = []
        if not focus_characters:
            return sections

        focus_section = []
        for name in focus_characters[:5]:
            cs = self.db.get_character_state(work_id, name)
            if cs:
                focus_section.append(
                    f"{name}: 情绪={cs.emotional_state}, 位置={cs.location}, "
                    f"实力={cs.power_level}, 目标={', '.join(cs.active_goals[:3])}"
                )

                # Add memory context for focus characters
                if self.memory_mgr:
                    mem_ctx = self.memory_mgr.get_character_context(name, query="", include_layers=["short_term"])
                    if mem_ctx:
                        sections.append(self._make_section(f"memory_{name}", mem_ctx, 1))
            else:
                # Fallback: check entity table
                ent = self.db.get_entity_by_name(work_id, name)
                if ent:
                    props = ent.properties
                    desc = props.get("description", props.get("性格", props.get("personality", "")))
                    focus_section.append(f"{name}: {desc}"[:300])

        if focus_section:
            sections.append(self._make_section("character_focus", "\n".join(focus_section), 1))

        # All character states (background)
        all_states = self.db.get_active_characters(work_id)
        if all_states:
            bg = []
            for cs in all_states:
                name = cs.get("character_id", "")
                if name not in focus_characters:
                    bg.append(f"{name}: {cs.get('emotional_state', '')} @ {cs.get('location', '')}")
            if bg:
                sections.append(self._make_section("character_background", "\n".join(bg[:10]), 3))

        return sections

    def _gather_plot_sections(self, work_id: str) -> List[ContextSection]:
        sections = []
        if not self.planner:
            return sections

        active = self.planner.get_active_arcs(work_id)
        main_arcs = [a for a in active if a["level"] in ("main", "world", "endgame")]
        if main_arcs:
            text = "\n".join(
                f"[{a['level']}] {a['title']}: {a.get('description', '')[:300]}"
                for a in main_arcs[:3]
            )
            sections.append(self._make_section("plot_background", text, 2))

        chapter_arcs = [a for a in active if a["level"] == "chapter"]
        if chapter_arcs:
            ca = chapter_arcs[0]
            sections.append(self._make_section(
                "plot_current",
                f"当前: {ca['title']} ({ca.get('status', '')})\n{ca.get('description', '')[:300]}",
                1,
            ))

        return sections

    def _gather_chapter_sections(self, work_id: str) -> List[ContextSection]:
        sections = []
        chapters = self.db.get_recent_chapters(work_id, n=3)
        if chapters:
            text = "\n".join(
                f"{ch.get('title', '')}: {ch.get('summary', ch.get('content_preview', ''))[:300]}"
                for ch in chapters
            )
            sections.append(self._make_section("recent_chapters", text, 1))
        return sections

    def _gather_memory_sections(self, work_id: str, query: str) -> List[ContextSection]:
        sections = []
        if not self.memory_mgr or not query:
            return sections

        chars = self._get_active_character_names(work_id)
        for name in chars[:3]:
            ctx = self.memory_mgr.get_character_context(name, query=query)
            if ctx:
                sections.append(self._make_section(f"memory_{name}", ctx, 3))

        return sections

    # ================================================================
    # Scoring and compression
    # ================================================================

    def _adjust_priority(self, section: ContextSection, query: str) -> int:
        """Adjust priority based on query relevance."""
        if not query:
            return section.priority

        query_lower = query.lower()
        content_lower = section.content.lower()

        # Boost if section content matches query terms
        query_terms = [t for t in query_lower.split() if len(t) >= 2]
        if query_terms:
            matches = sum(1 for t in query_terms if t in content_lower)
            match_ratio = matches / len(query_terms)

            if match_ratio > 0.5:
                return max(0, section.priority - 2)
            elif match_ratio > 0.25:
                return max(0, section.priority - 1)

        return section.priority

    def _allocate_budget(self, sections: List[ContextSection],
                          total_budget: int,
                          current_chapter: int = 1,
                          plot_stage: Optional[dict] = None) -> OptimizedContext:
        """Allocate token budget across sections by priority.

        v5: when self.context_scorer is wired, ContextScorer's 0-1 score is used
        as a same-tier secondary sort key (priority stays 0-4 so to_prompt order
        is unchanged across tiers). This realizes the doc's claim that "a
        foreshadow unseen for 30 chapters can still be retained if its mainline
        weight is high" — high-score items win the leftover slots within tier 2.
        """
        # Calculate token estimates
        for s in sections:
            s.estimated_tokens = self.estimate_tokens(s.content)

        # Sort: tier 0..4 first, then within tier by score desc (if scorer wired),
        # finally by token size desc as a stable tiebreaker.
        if self.context_scorer is not None:
            ctx = {"chapter": current_chapter,
                   "plot_stage": plot_stage or {"objective": ""}}
            scored = {}
            for s in sections:
                item = s.to_dict()
                item["content"] = s.content
                item["name"] = s.name
                scored[id(s)] = self.context_scorer.score(item, ctx)
            sections.sort(key=lambda s: (s.priority, -scored[id(s)],
                                          -s.estimated_tokens))
        else:
            sections.sort(key=lambda s: (s.priority, -s.estimated_tokens))

        included: List[ContextSection] = []
        excluded: List[str] = []
        truncated: List[str] = []
        used_tokens = 0
        priority_dist: Dict[str, int] = {}

        for s in sections:
            if used_tokens >= total_budget:
                excluded.append(s.name)
                continue

            remaining = total_budget - used_tokens

            if s.estimated_tokens <= remaining:
                # Fits as-is
                included.append(s)
                used_tokens += s.estimated_tokens
                priority_dist[str(s.priority)] = priority_dist.get(str(s.priority), 0) + s.estimated_tokens
            elif s.priority <= 2 and remaining > 100:
                # High/medium priority: compress to fit
                s.content = self.truncate_to_budget(s.content, remaining, preserve_head=True)
                s.estimated_tokens = self.estimate_tokens(s.content)
                included.append(s)
                used_tokens += s.estimated_tokens
                truncated.append(s.name)
                priority_dist[str(s.priority)] = priority_dist.get(str(s.priority), 0) + s.estimated_tokens
            else:
                # Low priority or insufficient remaining budget: skip
                excluded.append(s.name)

        compression = (sum(s.estimated_tokens for s in sections) - used_tokens) / max(
            sum(s.estimated_tokens for s in sections), 1
        )

        return OptimizedContext(
            sections=included,
            total_estimated_tokens=used_tokens,
            budget=total_budget,
            compression_ratio=round(compression, 2),
            excluded_sections=excluded,
            truncated_sections=truncated,
            priority_distribution=priority_dist,
        )

    # Maps a section name/source to a DynamicTokenAllocator category bucket.
    # Sections not listed fall back to "plot" (the default catch-all).
    _SECTION_CATEGORY = {
        # character bucket
        "角色状态": "character", "character_states": "character",
        "角色行为约束": "character", "角色弧线": "character",
        "已设定角色": "character", "character_focus": "character",
        "character_mind": "character", "character_background": "character",
        "character_state": "character",
        # relationship bucket
        "关系演化": "relationship", "relationship": "relationship",
        # conflict bucket
        "冲突": "conflict", "active_conflicts": "conflict",
        "conflict_context": "conflict", "剧情冲突": "conflict",
        # plot bucket (default catch-all)
        "叙事图": "plot", "剧情节点": "plot", "plot_current": "plot",
        "arc_progress": "plot", "plot_arc_context": "plot",
        "活跃任务": "plot", "fact_graph": "plot", "压缩上下文 (三级压缩)": "plot",
        # world bucket
        "世界观约束": "world", "world_constraints": "world",
        "世界状态": "world", "world_state": "world", "world_rules": "world",
        "卷结构": "world", "卷信息": "world", "full_worldview": "world",
        # suspense bucket
        "active_suspense": "suspense", "悬念进度": "suspense",
        # dialogue bucket
        "scene_plan": "dialogue", "场景节拍": "dialogue",
        "对话指令": "dialogue", "director_ctx": "dialogue",
    }

    def _allocate_budget_by_category(self, sections: List[ContextSection],
                                      total_budget: int, chapter_type: str,
                                      current_chapter: int = 1,
                                      plot_stage: Optional[dict] = None) -> OptimizedContext:
        """v5: category-based budget allocation.

        Splits total_budget into per-category sub-pools via
        DynamicTokenAllocator, then greedily fills each pool (priority ->
        ContextScorer score -> token size). Low-priority overflow across the
        whole-chapter total still gets dropped. Falls back to single-pool logic
        when allocator returns an empty dict.
        """
        # 1. token estimates + ContextScorer secondary key (same as _allocate_budget)
        for s in sections:
            s.estimated_tokens = self.estimate_tokens(s.content)

        ctx = None
        scored = {}
        if self.context_scorer is not None:
            ctx = {"chapter": current_chapter,
                   "plot_stage": plot_stage or {"objective": ""}}
            for s in sections:
                item = s.to_dict()
                item["content"] = s.content
                item["name"] = s.name
                scored[id(s)] = self.context_scorer.score(item, ctx)

        def sort_key(s: ContextSection):
            sc = scored.get(id(s), 0.0)
            return (s.priority, -sc, -s.estimated_tokens)

        sections.sort(key=sort_key)

        # 2. per-category budget from allocator
        cat_budgets = self.token_allocator.allocate(chapter_type)
        if not cat_budgets:
            # allocator returned nothing — delegate to legacy single-pool path
            return self._allocate_budget(sections, total_budget,
                                         current_chapter, plot_stage)

        used_per_cat: Dict[str, int] = {k: 0 for k in cat_budgets}
        # "plot" is the catch-all for unmapped sections; ensure it exists.
        if "plot" not in used_per_cat:
            used_per_cat["plot"] = 0
            cat_budgets["plot"] = max(cat_budgets.get("plot", 0),
                                      int(total_budget * 0.25))

        included: List[ContextSection] = []
        excluded: List[str] = []
        truncated: List[str] = []
        priority_dist: Dict[str, int] = {}
        used_tokens = 0

        for s in sections:
            if used_tokens >= total_budget:
                excluded.append(s.name)
                continue

            cat = self._SECTION_CATEGORY.get(s.name or s.source, "plot")
            cat_cap = cat_budgets.get(cat, cat_budgets.get("plot", total_budget))
            cat_used = used_per_cat.get(cat, used_per_cat.get("plot", 0))

            remaining_total = total_budget - used_tokens
            remaining_cat = cat_cap - cat_used

            if s.estimated_tokens <= min(remaining_total, remaining_cat):
                # Fits both pool caps
                included.append(s)
                used_tokens += s.estimated_tokens
                used_per_cat[cat] = cat_used + s.estimated_tokens
                priority_dist[str(s.priority)] = priority_dist.get(str(s.priority), 0) + s.estimated_tokens
            elif s.priority <= 2 and remaining_cat > 100 and remaining_total > 100:
                # High/medium priority: compress to fit the tighter of the two caps
                cap = min(remaining_cat, remaining_total)
                s.content = self.truncate_to_budget(s.content, cap, preserve_head=True)
                s.estimated_tokens = self.estimate_tokens(s.content)
                included.append(s)
                used_tokens += s.estimated_tokens
                used_per_cat[cat] = cat_used + s.estimated_tokens
                truncated.append(s.name)
                priority_dist[str(s.priority)] = priority_dist.get(str(s.priority), 0) + s.estimated_tokens
            else:
                excluded.append(s.name)

        compression = (sum(s.estimated_tokens for s in sections) - used_tokens) / max(
            sum(s.estimated_tokens for s in sections), 1
        )

        return OptimizedContext(
            sections=included,
            total_estimated_tokens=used_tokens,
            budget=total_budget,
            compression_ratio=round(compression, 2),
            excluded_sections=excluded,
            truncated_sections=truncated,
            priority_distribution=priority_dist,
        )

    def compress_section(self, section: ContextSection,
                         target_tokens: int) -> ContextSection:
        """Compress a section to fit within target tokens."""
        if section.estimated_tokens <= target_tokens:
            return section

        section.content = self.truncate_to_budget(
            section.content, target_tokens, preserve_head=True,
        )
        section.estimated_tokens = self.estimate_tokens(section.content)
        return section

    # ================================================================
    # Output helpers
    # ================================================================

    @staticmethod
    def _format_scenes(scenes: List[dict]) -> str:
        """Format scene plans into prompt text (v3 with beats/tension/goals)."""
        lines = []
        for i, s in enumerate(scenes):
            lines.append(f"场景{i + 1}: {s.get('title', '')}")
            if s.get("objective"):
                lines.append(f"  目标: {s['objective']}")
            if s.get("conflict"):
                lines.append(f"  冲突: {s['conflict']}")
            if s.get("reveal"):
                lines.append(f"  揭示: {s['reveal']}")
            if s.get("reader_goal") or s.get("emotion_goal"):
                lines.append(f"  叙事目标: 读者体验={s.get('reader_goal','')} 情感目标={s.get('emotion_goal','')}")
            if s.get("drama_type"):
                lines.append(f"  戏剧类型: {s['drama_type']}")
            beats = s.get("beats", [])
            if beats:
                t_start = s.get("tension_start", 50)
                t_end = s.get("tension_end", 60)
                lines.append(f"  张力弧线: {t_start:.0f}→{t_end:.0f}")
                lines.append(f"  节拍结构:")
                for b in beats:
                    if isinstance(b, dict):
                        lines.append(f"    [{b.get('beat_type','')}] {b.get('description','')}")
            if s.get("emotional_change"):
                lines.append(f"  情感变化: {s['emotional_change']}")
            if s.get("relationship_change"):
                lines.append(f"  关系变化: {s['relationship_change']}")
            if s.get("characters"):
                chars = s["characters"]
                if isinstance(chars, list):
                    lines.append(f"  出场角色: {', '.join(chars)}")
            if s.get("location"):
                lines.append(f"  地点: {s['location']}")
            if s.get("word_count_target"):
                lines.append(f"  目标字数: {s['word_count_target']}")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _format_arc_progress(progress: dict) -> str:
        """Format arc progress data into prompt text."""
        lines = []
        for arc_type, info in progress.items():
            lines.append(f"  {arc_type}: {info.get('count', 0)}个弧线, 平均进度 {info.get('average_progress', 0)}%")
        return "\n".join(lines) if lines else "暂无弧线进度数据"

    @staticmethod
    def _make_section(name: str, content: str, priority: int = 2) -> ContextSection:
        return ContextSection(
            name=name, content=content, priority=priority,
            estimated_tokens=NarrativeContextEngine.estimate_tokens(content),
            source=name,
        )

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Rough token estimation: Chinese ~1 char/token, English ~4 chars/token."""
        if not text:
            return 0
        chinese_chars = sum(1 for c in text if '一' <= c <= '鿿')
        other_chars = len(text) - chinese_chars
        return chinese_chars + (other_chars // 4)

    @staticmethod
    def truncate_to_budget(text: str, budget_tokens: int,
                           preserve_head: bool = True) -> str:
        """Truncate text to fit within token budget."""
        if not text or budget_tokens <= 0:
            return ""

        estimated = NarrativeContextEngine.estimate_tokens(text)
        if estimated <= budget_tokens:
            return text

        # Progressive truncation
        ratio = budget_tokens / max(estimated, 1)

        if preserve_head:
            # Keep first part, trim from end
            char_limit = int(len(text) * ratio * 0.9)
            return text[:char_limit] + "\n..."
        else:
            # Keep first and last parts (for long lists)
            half_budget = budget_tokens // 2
            head_chars = int(len(text) * half_budget / max(estimated, 1))
            tail_start = int(len(text) * (1 - half_budget / max(estimated, 1)))
            return text[:head_chars] + "\n...\n" + text[tail_start:]

    def _get_active_character_names(self, work_id: str) -> List[str]:
        """Get names of active characters from entity table."""
        chars = self.db.get_entities_by_type(work_id, "character")
        return [c.name for c in chars[:10]]
