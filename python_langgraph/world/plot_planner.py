"""
Hierarchical Plot Planner - Phase 1 MVP.
6-level planning hierarchy: Endgame → World → Main → Chapter → Scene → Dialogue.

Replaces flat Plot/PlotEvent model with nested arc-based planning.
Integrates with WorldStateDB for persistence and existing PlotEngine for compatibility.
"""

import json
import uuid
from typing import Dict, List, Optional, Any, Callable
from datetime import datetime
from dataclasses import dataclass, field
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("world.plot_planner")



# ============================================================
# Data Classes
# ============================================================

ARC_LEVELS = ["endgame", "world", "main", "volume", "chapter", "scene", "dialogue"]


@dataclass
class Beat:
    """A single narrative beat within an arc."""
    id: str
    arc_id: str
    beat_type: str       # plot, character, dialogue, conflict, revelation, action, transition, plot_advance, foreshadow, payoff
    description: str
    characters: List[str] = field(default_factory=list)
    location: Optional[str] = None
    tension_delta: int = 0       # -10 to +10
    completed: bool = False
    dialogue_hint: str = ""      # hint for dialogue generation
    order: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "arc_id": self.arc_id, "beat_type": self.beat_type,
            "description": self.description, "characters": self.characters,
            "location": self.location, "tension_delta": self.tension_delta,
            "completed": self.completed, "dialogue_hint": self.dialogue_hint,
            "order": self.order,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Beat":
        return cls(
            id=data.get("id", ""), arc_id=data.get("arc_id", ""),
            beat_type=data.get("beat_type", "plot"),
            description=data.get("description", ""),
            characters=data.get("characters", []),
            location=data.get("location"),
            tension_delta=data.get("tension_delta", 0),
            completed=data.get("completed", False),
            dialogue_hint=data.get("dialogue_hint", ""),
            order=data.get("order", 0),
        )


def _uid(prefix: str = "") -> str:
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    r = uuid.uuid4().hex[:6]
    return f"{prefix}_{ts}_{r}" if prefix else f"{ts}_{r}"


def _now() -> str:
    return datetime.now().isoformat()


# ============================================================
# Hierarchical Planner
# ============================================================

class HierarchicalPlanner:
    """
    6-level hierarchical plot planner.
    Uses WorldStateDB for arc persistence and LLM for plan generation.
    """

    def __init__(self, db, model_config: Optional[dict] = None):
        """
        Args:
            db: WorldStateDB instance
            model_config: optional model config dict with provider, api_key, base_url, model, proxy
        """
        self.db = db
        self.model_config = model_config or {}
        self._beats_cache: Dict[str, List[Beat]] = {}  # arc_id -> beats

    # ================================================================
    # Arc Management
    # ================================================================

    def create_arc(self, work_id: str, level: str, title: str,
                   description: str = "", parent_id: Optional[str] = None,
                   arc_order: int = 0, metadata: Optional[dict] = None,
                   arc_type: str = "plot_arc",
                   current_progress: float = 0.0,
                   start_chapter: Optional[int] = None,
                   end_chapter: Optional[int] = None) -> dict:
        """Create a new arc at any level. Returns the arc dict."""
        arc = self.db.create_arc(
            work_id=work_id, level=level, title=title,
            parent_id=parent_id, description=description,
            arc_order=arc_order, arc_type=arc_type,
            current_progress=current_progress,
            start_chapter=start_chapter, end_chapter=end_chapter,
        )
        if metadata:
            self.db.update_arc(arc.id, metadata=json.dumps(metadata, ensure_ascii=False))
        return arc.to_dict()

    def get_arc(self, arc_id: str) -> Optional[dict]:
        arc = self.db.get_arc(arc_id)
        return arc.to_dict() if arc else None

    def get_arc_tree(self, work_id: str) -> List[dict]:
        """Return full nested arc hierarchy for a work."""
        return self.db.get_arc_tree(work_id)

    def get_active_arcs(self, work_id: str) -> List[dict]:
        """Get all arcs that are planned or active."""
        conn = self.db.get_conn()
        rows = conn.execute(
            "SELECT * FROM arc_definitions WHERE work_id = ? AND status IN ('planned', 'active') ORDER BY level, arc_order",
            (work_id,),
        ).fetchall()
        from .world_state_db import ArcDefinition
        return [ArcDefinition.from_row(r).to_dict() for r in rows]

    def get_arc_children(self, parent_arc_id: str) -> List[dict]:
        arcs = self.db.get_arc_children(parent_arc_id)
        return [a.to_dict() for a in arcs]

    def update_arc_status(self, arc_id: str, status: str) -> bool:
        return self.db.update_arc_status(arc_id, status)

    def get_arcs_by_level(self, work_id: str, level: str) -> List[dict]:
        arcs = self.db.get_arcs_by_level(work_id, level)
        return [a.to_dict() for a in arcs]

    def get_arcs_by_type(self, work_id: str, arc_type: str) -> List[dict]:
        arcs = self.db.get_arcs_by_type(work_id, arc_type)
        return [a.to_dict() for a in arcs]

    # ================================================================
    # Top-level Planning (LLM-driven)
    # ================================================================

    async def plan_endgame(self, work_id: str, genre: str, theme: str = "",
                           characters_list: Optional[List[str]] = None,
                           llm_fn: Optional[Callable] = None) -> dict:
        """Plan the endgame arc — the ultimate story resolution."""
        existing = self.db.get_arcs_by_level(work_id, "endgame")
        if existing:
            return existing[0].to_dict()

        arc = self.create_arc(work_id, level="endgame",
                              title=f"终局 - {theme or '故事结局'}",
                              description="故事的最终结局和所有线索的收束")

        if llm_fn:
            chars_str = ", ".join(characters_list or [])
            system = "你是故事架构师。规划一个令人满意的故事终局。"
            user = f"""作品类型：{genre}
主题：{theme or '未指定'}
主要角色：{chars_str or '未指定'}

请为这部作品设计一个终局（2-3句话），包含：
1. 最终的高潮场景
2. 主角的最终命运
3. 主题的最终表达"""
            try:
                response = llm_fn(system, user)
                self.db.update_arc(arc["id"], description=response.strip()[:1000])
                arc["description"] = response.strip()[:1000]
            except Exception as e:
                _logger.error(f"LLM plan_endgame failed: {e}")

        return arc

    async def plan_world_arc(self, work_id: str, title: str,
                             endgame_arc_id: Optional[str] = None,
                             description: str = "",
                             llm_fn: Optional[Callable] = None) -> dict:
        """Plan a world-level arc (multi-volume story arc)."""
        desc = description

        if llm_fn and endgame_arc_id:
            endgame = self.db.get_arc(endgame_arc_id)
            endgame_desc = endgame.description if endgame else ""
            system = "你是故事架构师。设计一个通往终局的中期故事弧。"
            user = f"""终局目标：{endgame_desc}
弧标题：{title}

请为这个弧写一个简短描述（2-3句话），说明这个弧如何推动故事走向终局。"""
            try:
                desc = llm_fn(system, user).strip()[:800]
            except Exception as e:
                _logger.error(f"LLM plan_world_arc failed: {e}")

        return self.create_arc(work_id, level="world", title=title,
                               parent_id=endgame_arc_id, description=desc)

    async def plan_main_arc(self, work_id: str, world_arc_id: Optional[str] = None,
                            arc_stage: str = "setup",
                            llm_fn: Optional[Callable] = None) -> dict:
        """Plan a main story arc (current major arc)."""
        stage_descriptions = {
            "setup": "建立世界观，介绍主要角色，设置初始目标",
            "rising_action": "冲突升级，障碍增加，角色成长",
            "climax": "最大冲突爆发，关键抉择",
            "falling_action": "后果展现，线索收束",
            "resolution": "问题解决，建立新平衡",
        }
        desc = stage_descriptions.get(arc_stage, "")

        if llm_fn and world_arc_id:
            parent = self.db.get_arc(world_arc_id)
            parent_desc = parent.description if parent else ""
            system = "你是故事架构师。规划故事的主要弧线。"
            user = f"""上级弧：{parent_desc}
当前阶段：{arc_stage} ({desc})

请为这个阶段设计具体的剧情方向（2-3句话），包含关键的冲突和转折。"""
            try:
                desc = llm_fn(system, user).strip()[:800]
            except Exception as e:
                _logger.error(f"LLM plan_main_arc failed: {e}")

        title_map = {"setup": "开端", "rising_action": "发展", "climax": "高潮",
                     "falling_action": "回落", "resolution": "结局"}
        return self.create_arc(work_id, level="main",
                               title=title_map.get(arc_stage, arc_stage),
                               parent_id=world_arc_id, description=desc)

    # ================================================================
    # Mid-level Planning
    # ================================================================

    async def plan_chapter_arc(self, work_id: str, main_arc_id: str,
                                chapter_num: int, tension_target: int = 50,
                                llm_fn: Optional[Callable] = None) -> dict:
        """Plan a single chapter arc with scene beats."""
        main_arc = self.db.get_arc(main_arc_id)
        context = main_arc.description if main_arc else ""

        chapters = self.db.get_arc_children(main_arc_id)
        order = len(chapters)

        arc = self.create_arc(
            work_id=work_id, level="chapter",
            title=f"第{chapter_num}章",
            parent_id=main_arc_id, arc_order=order,
        )

        if llm_fn:
            recent_chapters = self.db.get_recent_chapters(work_id, n=2)
            recent_summaries = "\n".join(
                f"- {ch.get('title', '')}: {ch.get('summary', '')}"
                for ch in recent_chapters
            )

            system = "你是章节规划师。为章节设计3-5个关键场景节拍。"
            user = f"""故事背景：{context}
最近章节摘要：
{recent_summaries}

目标张力：{tension_target}/100

请为这一章设计3-5个场景节拍，每个节拍一行，格式：
- [节拍类型: 剧情/角色/对话/冲突/揭示/动作] 描述

节拍应该推动故事发展，并让张力趋向目标值。"""
            try:
                response = llm_fn(system, user)
                beats = self._parse_beats(response.strip(), arc["id"])
                self._beats_cache[arc["id"]] = beats
            except Exception as e:
                _logger.error(f"LLM plan_chapter_arc failed: {e}")

        return arc

    def _parse_beats(self, text: str, arc_id: str) -> List[Beat]:
        """Parse beat descriptions from LLM output."""
        beats = []
        order = 0
        for line in text.split("\n"):
            line = line.strip()
            if not line.startswith("-"):
                continue
            # Extract beat type and description
            line = line.lstrip("- ").strip()
            beat_type = "plot"
            if line.startswith("["):
                bracket_end = line.find("]")
                if bracket_end > 0:
                    type_str = line[1:bracket_end].strip()
                    for t in ["剧情", "角色", "对话", "冲突", "揭示", "动作", "过渡"]:
                        if t in type_str:
                            type_map = {"剧情": "plot", "角色": "character", "对话": "dialogue",
                                        "冲突": "conflict", "揭示": "revelation", "动作": "action",
                                        "过渡": "transition"}
                            beat_type = type_map.get(t, "plot")
                            break
                    line = line[bracket_end + 1:].strip(" :：")
            beats.append(Beat(
                id=_uid("beat"), arc_id=arc_id, beat_type=beat_type,
                description=line[:500], order=order,
            ))
            order += 1
        return beats

    # ================================================================
    # Low-level Planning
    # ================================================================

    def plan_scene_beats(self, chapter_arc_id: str,
                         num_beats: int = 5) -> List[Beat]:
        """Generate or retrieve scene beats for a chapter arc."""
        cached = self._beats_cache.get(chapter_arc_id)
        if cached:
            return cached

        # Generate default beats if no LLM plan
        beats = []
        default_beats = [
            ("action", "开场场景，建立当前局势", 2),
            ("character", "角色反应和内心活动", 0),
            ("conflict", "冲突升级或新障碍出现", 5),
            ("dialogue", "关键对话或信息揭示", 0),
            ("transition", "过渡到下一场景，留下悬念", 3),
        ]
        for i, (btype, desc, tension) in enumerate(default_beats[:num_beats]):
            beats.append(Beat(
                id=_uid("beat"), arc_id=chapter_arc_id,
                beat_type=btype, description=desc,
                tension_delta=tension, order=i,
            ))
        self._beats_cache[chapter_arc_id] = beats
        return beats

    def get_next_beat(self, chapter_arc_id: str) -> Optional[Beat]:
        """Get the next uncompleted beat for a chapter arc."""
        beats = self._beats_cache.get(chapter_arc_id, [])
        if not beats:
            beats = self.plan_scene_beats(chapter_arc_id)
        for beat in sorted(beats, key=lambda b: b.order):
            if not beat.completed:
                return beat
        return None

    def complete_beat(self, beat_id: str, outcome: str = "") -> bool:
        """Mark a beat as completed."""
        for arc_id, beats in self._beats_cache.items():
            for beat in beats:
                if beat.id == beat_id:
                    beat.completed = True
                    if outcome:
                        beat.description += f" [结果: {outcome[:200]}]"
                    return True
        return False

    # ================================================================
    # Chapter title generation
    # ================================================================

    async def generate_chapter_title(self, chapter_arc: dict,
                                      context: dict,
                                      llm_fn: Optional[Callable] = None) -> str:
        """Generate a chapter title based on arc content."""
        if not llm_fn:
            return chapter_arc.get("title", "未命名")

        beats = self._beats_cache.get(chapter_arc.get("id", ""), [])
        beats_text = "\n".join(f"- {b.description}" for b in beats)

        system = "你是网文章节标题专家。生成一个吸引人的章节标题。"
        user = f"""章节场景：
{beats_text or chapter_arc.get('description', '')}

请生成一个章节标题（8-15字），要求：
1. 概括本章核心内容
2. 有网文风格的吸引力
3. 只返回标题，不要其他内容"""
        try:
            return llm_fn(system, user).strip()[:50]
        except Exception:
            return chapter_arc.get("title", "未命名")

    # ================================================================
    # Runtime & Progress
    # ================================================================

    def get_current_arc_progress(self, work_id: str) -> dict:
        """Get progress summary of all arcs for a work."""
        arcs = self.get_active_arcs(work_id)
        by_level: Dict[str, list] = {}
        for a in arcs:
            lvl = a["level"]
            if lvl not in by_level:
                by_level[lvl] = []
            by_level[lvl].append(a)

        return {
            "work_id": work_id,
            "total_active_arcs": len(arcs),
            "by_level": {lvl: len(items) for lvl, items in by_level.items()},
            "levels_present": list(by_level.keys()),
        }

    def auto_expand(self, work_id: str, parent_arc_id: str,
                    target_level: str = "chapter") -> List[dict]:
        """
        Automatically create child arcs from a parent arc.
        Expands until reaching target_level.
        """
        parent = self.db.get_arc(parent_arc_id)
        if not parent:
            return []

        level_order = {v: i for i, v in enumerate(ARC_LEVELS)}
        current_idx = level_order.get(parent.level, 3)
        target_idx = level_order.get(target_level, 4)
        if current_idx >= target_idx:
            return []

        created = []
        next_level = ARC_LEVELS[current_idx + 1]

        # Create one child at the next level
        child = self.create_arc(
            work_id=work_id, level=next_level,
            title=f"{parent.title} - 子弧",
            parent_id=parent_arc_id,
            description=parent.description[:200],
        )
        created.append(child)

        # Recurse if we need to go deeper
        if next_level != target_level:
            created.extend(self.auto_expand(work_id, child["id"], target_level))

        return created

    def recommend_next_arc(self, work_id: str) -> Optional[dict]:
        """Recommend the next arc that needs planning attention."""
        # Priority: complete planned arcs before starting new ones
        active = self.get_active_arcs(work_id)

        # Find chapter-level arcs that are planned but have no beats
        chapter_arcs = [a for a in active if a["level"] == "chapter"]
        for ca in chapter_arcs:
            if ca["id"] not in self._beats_cache or not self._beats_cache[ca["id"]]:
                return ca

        # If all chapters have beats, find the next uncompleted one
        for ca in chapter_arcs:
            beats = self._beats_cache.get(ca["id"], [])
            if any(not b.completed for b in beats):
                return ca

        return None

    # ================================================================
    # PlotEngine Compatibility (import/export)
    # ================================================================

    def import_from_plot_engine(self, plot_engine, work_id: str) -> int:
        """Import existing plots from PlotEngine into hierarchical arcs. Returns count."""
        count = 0
        for plot in plot_engine.plots:
            # Create main-level arc for each plot
            arc = self.db.create_arc(
                work_id=work_id, level="main", title=plot.title,
                description=f"目标: {plot.goal}\n冲突: {plot.conflict}",
                arc_order=0,
            )
            self.db.update_arc(arc.id, metadata=json.dumps({
                "conflict_type": plot.conflict_type,
                "difficulty": plot.difficulty,
                "urgency": plot.urgency,
                "tags": plot.tags,
                "source": "plot_engine_import",
            }, ensure_ascii=False))

            # Import events as chapter-level arcs
            for i, event in enumerate(plot.events):
                self.db.create_arc(
                    work_id=work_id, level="chapter",
                    title=event.title, parent_id=arc.id,
                    description=event.description, arc_order=i,
                )
            count += 1
        return count

    def export_to_plot_engine(self, work_id: str):
        """Export hierarchical arcs back to PlotEngine-compatible format."""
        from .plot_engine import Plot, PlotEvent, PlotEngine

        plot_engine = PlotEngine()
        main_arcs = self.db.get_arcs_by_level(work_id, "main")

        for arc in main_arcs:
            meta = json.loads(arc.metadata) if arc.metadata else {}
            children = self.db.get_arc_children(arc.id)

            plot = Plot(
                id=arc.id, title=arc.title,
                goal=arc.description[:200],
                conflict=meta.get("conflict_type", "resource"),
                conflict_type=meta.get("conflict_type", "resource"),
                difficulty=meta.get("difficulty", 5),
                urgency=meta.get("urgency", 5),
                status=arc.status,
                tags=meta.get("tags", []),
                parent_id=arc.parent_id,
            )

            for child in children:
                event = PlotEvent(
                    id=child.id, title=child.title,
                    description=child.description,
                    completed=(child.status == "completed"),
                )
                plot.events.append(event)

            plot_engine.add_plot(plot)

        return plot_engine

