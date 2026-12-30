"""
Context Builder - 上下文拼装引擎 (DEPRECATED)

系统化拼装写作上下文，整合剧情、角色、世界、记忆等信息。

**已弃用**: 请使用 NarrativeContextEngine 代替。
- ContextBuilder.build_for_chapter_writing() → NarrativeContextEngine.build_for_chapter_writing()
- ContextBuilder.build() → NarrativeContextEngine.build()
- ContextBuilder.build_optimized() → NarrativeContextEngine.build_for_decision()

保留此文件仅用于向后兼容。新代码应使用 NarrativeContextEngine。
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime

from .story_state import StoryState, ArcStage
from .plot_engine import Plot, PlotEvent
from ..character.character import Character, DynamicState
from .world_agent import WorldAgent


@dataclass
class CharacterDecision:
    """角色决策"""
    character_name: str
    action: str                           # 行动
    motivation: str = ""                  # 动机
    expected_outcome: str = ""            # 预期结果
    emotional_state: str = "平静"         # 情绪状态
    relationships_affected: Dict[str, int] = field(default_factory=dict)  # 受影响的关系


@dataclass
class PlotDecision:
    """剧情决策"""
    plot_id: str
    title: str
    description: str
    tension_target: int = 50              # 目标张力
    stage: str = ArcStage.RISING_ACTION.value
    events: List[Dict[str, Any]] = field(default_factory=list)
    characters_involved: List[str] = field(default_factory=list)
    conflicts: List[str] = field(default_factory=list)


@dataclass
class WorldConstraints:
    """世界约束"""
    power_limitations: List[str] = field(default_factory=list)
    taboos: List[str] = field(default_factory=list)
    faction_rules: List[str] = field(default_factory=list)
    geography_notes: List[str] = field(default_factory=list)


@dataclass
class WritingContext:
    """写作上下文"""
    # 作品信息
    work_id: str
    novel_title: str
    novel_genre: str

    # 角色状态
    character_states: str = ""

    # 剧情节点
    plot_context: str = ""

    # 世界约束
    world_constraints: str = ""

    # 时间线 (timeline events)
    timeline_context: str = ""

    # 历史记忆
    memory_context: str = ""

    # 最近章节
    recent_chapters: str = ""

    # 当前章节
    current_chapter_title: str = ""
    current_chapter_excerpt: str = ""

    # 文风要求
    style_guide: str = ""

    # 张力目标
    tension_target: int = 50

    # 本章大纲（per-chapter outline injection）
    chapter_outline: str = ""
    chapter_key_events: str = ""
    chapter_characters: str = ""

    # Canon 既定事实（F1：权威度排序 既定事实 > 大纲 > 近文）
    canon_context: str = ""

    # 出场角色静态硬卡（F4：性别/外貌/能力边界硬约束）
    character_cards: str = ""

    # 角色行为约束 (Character-Driven v2)
    behavior_constraints: str = ""

    # 用户请求
    user_request: str = ""

    def to_prompt(self) -> str:
        """转换为提示词格式"""
        sections = []

        sections.append(f"【作品信息】")
        sections.append(f"作品ID: {self.work_id}")
        sections.append(f"书名: {self.novel_title}")
        sections.append(f"类型: {self.novel_genre}")
        sections.append("")

        if self.chapter_outline:
            # F3 大纲降权：大纲不是最高权威——既定事实优先，已发生事件不得重演
            sections.append(f"【本章大纲】")
            sections.append(f"剧情概要：{self.chapter_outline}")
            if self.chapter_key_events:
                sections.append(f"关键事件：\n{self.chapter_key_events}")
            if self.chapter_characters:
                sections.append(f"出场角色：{self.chapter_characters}")
            sections.append(
                "（在不与既定事实矛盾的前提下遵循本大纲；"
                "大纲中已发生的事件不得重演，直接推进其后果。）"
            )
            sections.append("")

        if self.canon_context:
            sections.append(f"【既定事实 — 不得矛盾、不得当作新信息重复揭示】")
            sections.append(self.canon_context)
            sections.append("")

        if self.character_cards:
            sections.append(self.character_cards)
            sections.append("")

        if self.behavior_constraints:
            sections.append(f"【角色行为约束 — 必须严格遵守】")
            sections.append(self.behavior_constraints)
            sections.append("")

        if self.character_states:
            sections.append(f"【角色状态】")
            sections.append(self.character_states)
            sections.append("")

        if self.plot_context:
            sections.append(f"【剧情节点】")
            sections.append(self.plot_context)
            sections.append("")

        if self.world_constraints:
            sections.append(f"【世界约束】")
            sections.append(self.world_constraints)
            sections.append("")

        if self.timeline_context:
            sections.append(f"【时间线 — 必须与时间顺序一致】")
            sections.append(self.timeline_context)
            sections.append("")

        if self.memory_context:
            sections.append(f"【历史记忆】")
            sections.append(self.memory_context)
            sections.append("")

        if self.recent_chapters:
            sections.append(f"【最近章节】")
            sections.append(self.recent_chapters)
            sections.append("")

        if self.current_chapter_excerpt:
            sections.append(f"【当前章节原文】")
            sections.append(self.current_chapter_excerpt)
            sections.append("")

        if self.style_guide:
            sections.append(f"【文风要求】")
            sections.append(self.style_guide)
            sections.append("")

        sections.append(f"【张力目标】{self.tension_target}")
        sections.append("")

        sections.append(f"【用户请求】{self.user_request}")

        return "\n".join(sections)


class ContextBuilder:
    """
    上下文拼装引擎

    职责：
    1. 整合各 Agent 的输出
    2. 拼装完整的写作上下文
    3. 管理上下文长度（token 优化）
    4. 生成结构化提示词
    """

    # 类型规则
    GENRE_RULES = {
        "玄幻": "保留境界成长、势力博弈与资源争夺，术法体系需有层级与代价，避免现代口语过重。",
        "仙侠": "强化修行门派、因果机缘与道心冲突，术法/法宝命名要有古风语感，节奏可张弛有度。",
        "都市": "场景与职业生活要贴近现代城市现实，对话口语自然，冲突多来自人际/职场/利益。",
        "历史": "遵守时代制度与称谓礼制，避免现代词汇穿帮，事件因果需符合历史语境。",
        "科幻": "核心技术设定要自洽并影响剧情，术语统一，冲突围绕技术边界与社会后果展开。",
        "悬疑": "信息披露要分层，线索与误导并行，推理链可回溯，避免过早揭底。",
        "言情": "情感推进要有阶段与阻力，人物情绪变化细腻，互动避免模板化台词。",
        "游戏": "规则、数值或副本机制要明确，成长反馈清晰，任务驱动与剧情驱动结合。",
        "其他": "保持文风统一，围绕当前设定推进剧情，避免跳脱题材。",
    }

    # 最大长度限制（字符）
    MAX_CHARACTER_STATES = 800
    MAX_PLOT_CONTEXT = 600
    MAX_WORLD_CONSTRAINTS = 400
    MAX_MEMORY_CONTEXT = 1000
    MAX_RECENT_CHAPTERS = 2200
    MAX_CURRENT_EXCERPT = 1500

    def __init__(self):
        pass

    def build(
        self,
        work_id: str,
        novel_title: str,
        novel_genre: str,
        story_state: Optional[StoryState] = None,
        plot_decision: Optional[PlotDecision] = None,
        character_decisions: Optional[List[CharacterDecision]] = None,
        world_constraints: Optional[WorldConstraints] = None,
        memory_context: str = "",
        recent_chapters: List[Dict[str, Any]] = None,
        current_chapter_title: str = "",
        current_chapter_excerpt: str = "",
        user_request: str = "",
        chapter_outline: str = "",
        chapter_key_events: str = "",
        chapter_characters: str = "",
    ) -> WritingContext:
        """
        拼装完整的写作上下文
        """
        # 格式化各部分
        character_states_text = self._format_character_states(
            story_state, character_decisions
        )
        plot_context_text = self._format_plot_context(plot_decision, story_state)
        world_constraints_text = self._format_world_constraints(world_constraints, story_state)
        recent_chapters_text = self._format_recent_chapters(recent_chapters or [])
        style_guide = self._get_style_guide(novel_genre, story_state)

        # 获取张力目标
        tension_target = 50
        if plot_decision:
            tension_target = plot_decision.tension_target
        elif story_state:
            tension_target = story_state.tension

        return WritingContext(
            work_id=work_id,
            novel_title=novel_title,
            novel_genre=novel_genre,
            character_states=self._clip(character_states_text, self.MAX_CHARACTER_STATES),
            plot_context=self._clip(plot_context_text, self.MAX_PLOT_CONTEXT),
            world_constraints=self._clip(world_constraints_text, self.MAX_WORLD_CONSTRAINTS),
            memory_context=self._clip(memory_context, self.MAX_MEMORY_CONTEXT),
            recent_chapters=self._clip(recent_chapters_text, self.MAX_RECENT_CHAPTERS),
            current_chapter_title=current_chapter_title,
            current_chapter_excerpt=self._clip(current_chapter_excerpt, self.MAX_CURRENT_EXCERPT),
            style_guide=style_guide,
            tension_target=tension_target,
            user_request=user_request,
            chapter_outline=chapter_outline,
            chapter_key_events=chapter_key_events,
            chapter_characters=chapter_characters,
        )

    def _format_character_states(
        self,
        story_state: Optional[StoryState],
        character_decisions: Optional[List[CharacterDecision]],
    ) -> str:
        """格式化角色状态"""
        lines = []

        # 从故事状态获取角色信息
        if story_state and story_state.character_states:
            for char_name, char_state in story_state.character_states.items():
                line = f"【{char_name}】"
                if char_state.emotional_state:
                    line += f" 情绪: {char_state.emotional_state}"
                if char_state.location:
                    line += f" 位置: {char_state.location}"
                if char_state.power_level:
                    line += f" 实力: {char_state.power_level}"
                lines.append(line)

        # 添加角色决策
        if character_decisions:
            lines.append("\n角色行动:")
            for decision in character_decisions:
                line = f"【{decision.character_name}】"
                line += f" 行动: {decision.action}"
                if decision.motivation:
                    line += f" 动机: {decision.motivation}"
                if decision.emotional_state != "平静":
                    line += f" 情绪: {decision.emotional_state}"
                lines.append(line)

        return "\n".join(lines)

    def _format_plot_context(
        self,
        plot_decision: Optional[PlotDecision],
        story_state: Optional[StoryState],
    ) -> str:
        """格式化剧情上下文"""
        lines = []

        if story_state:
            if story_state.current_arc:
                lines.append(f"当前篇章: {story_state.current_arc}")
            lines.append(f"剧情阶段: {story_state.arc_stage}")
            lines.append(f"进度: {story_state.plot_progress * 100:.1f}%")
            lines.append(f"张力: {story_state.tension}/100")

            if story_state.pending_events:
                lines.append(f"待处理事件: {', '.join(story_state.pending_events[:3])}")

            if story_state.foreshadowing_ids:
                lines.append(f"兼容伏笔镜像: {len(story_state.foreshadowing_ids)} 个（主状态以 Canon OS 为准）")

        if plot_decision:
            lines.append(f"\n当前剧情: {plot_decision.title}")
            lines.append(plot_decision.description)

            if plot_decision.events:
                lines.append("\n事件序列:")
                for i, event in enumerate(plot_decision.events[:4]):
                    lines.append(f"  {i+1}. {event.get('title', '')}")

        return "\n".join(lines)

    def _format_world_constraints(
        self,
        constraints: Optional[WorldConstraints],
        story_state: Optional[StoryState],
    ) -> str:
        """格式化世界约束"""
        lines = []

        if constraints:
            if constraints.power_limitations:
                lines.append("力量限制:")
                for limit in constraints.power_limitations[:3]:
                    lines.append(f"  - {limit}")

            if constraints.taboos:
                lines.append("禁忌:")
                for taboo in constraints.taboos[:3]:
                    lines.append(f"  - {taboo}")

            if constraints.faction_rules:
                lines.append("阵营规则:")
                for rule in constraints.faction_rules[:3]:
                    lines.append(f"  - {rule}")

        if story_state and story_state.active_factions:
            lines.append(f"活跃阵营: {', '.join(story_state.active_factions[:3])}")

        return "\n".join(lines)

    # 上一章结尾原文注入长度；摘要部分单独限额，保证结尾块不被外层 _clip 挤掉
    ENDING_EXCERPT_CHARS = 400
    RECENT_SUMMARIES_BUDGET = 1000

    def _format_recent_chapters(self, chapters: List[Dict[str, Any]]) -> str:
        """格式化最近章节：前几章用摘要，末章额外附结尾原文与衔接契约。

        只给摘要时模型看不到上一章结束时刻的物理状态（人物在哪、危机是否
        解除），会按大纲把已发生的事件重演一遍（test9 第1↔2章矛盾）。
        """
        if not chapters:
            return ""

        lines = []
        for i, ch in enumerate(chapters[-3:]):  # 最近3章
            title = ch.get("title", f"章节 {i+1}")
            summary = ch.get("summary", "")
            content = ch.get("content", "")

            if summary:
                lines.append(f"【{title}】")
                lines.append(f"摘要: {summary}")
            elif content:
                lines.append(f"【{title}】")
                lines.append(content[:300] + "..." if len(content) > 300 else content)

        text = self._clip("\n\n".join(lines), self.RECENT_SUMMARIES_BUDGET)

        last_content = str(chapters[-1].get("content", "") or "").strip()
        if last_content:
            tail = last_content[-self.ENDING_EXCERPT_CHARS:]
            text += (
                "\n\n【上一章结尾实录 — 衔接契约】\n"
                f"……{tail}\n"
                "（本章必须从以上结尾状态无缝继续：人物位置、在场人员、"
                "未解除的危机与上文保持一致；禁止重演或改写已经发生的事件。）"
            )
        return text

    def _get_style_guide(
        self,
        genre: str,
        story_state: Optional[StoryState],
    ) -> str:
        """获取文风指南"""
        rule = self.GENRE_RULES.get(genre, self.GENRE_RULES["其他"])

        guide = f"类型约束: {rule}"

        # 根据张力添加节奏建议
        if story_state:
            tension = story_state.tension
            if tension > 80:
                guide += "\n节奏建议: 当前张力较高，适合快节奏、紧张的场景描写"
            elif tension < 30:
                guide += "\n节奏建议: 当前张力较低，适合铺垫、日常、情感描写"

        return guide

    def _clip(self, text: str, max_length: int) -> str:
        """裁剪文本到指定长度"""
        if len(text) <= max_length:
            return text
        return text[:max_length] + "..."

    def build_for_chapter_writing(
        self,
        work_id: str,
        novel_title: str,
        novel_genre: str,
        story_state: StoryState,
        plot_decision: PlotDecision,
        character_decisions: List[CharacterDecision],
        world_agent: Optional[WorldAgent] = None,
        memory_context: str = "",
        recent_chapters: List[Dict[str, Any]] = None,
        current_chapter_title: str = "",
        current_chapter_excerpt: str = "",
        user_request: str = "",
        chapter_outline: str = "",
        chapter_key_events: str = "",
        chapter_characters: str = "",
    ) -> WritingContext:
        """
        为章节写作构建上下文（便捷方法）
        """
        # 从 World Agent 获取约束
        world_constraints = None
        if world_agent:
            world_constraints = WorldConstraints(
                power_limitations=[],
                taboos=world_agent.taboos[:5],
                faction_rules=[],
                geography_notes=[],
            )

        return self.build(
            work_id=work_id,
            novel_title=novel_title,
            novel_genre=novel_genre,
            story_state=story_state,
            plot_decision=plot_decision,
            character_decisions=character_decisions,
            world_constraints=world_constraints,
            memory_context=memory_context,
            recent_chapters=recent_chapters,
            current_chapter_title=current_chapter_title,
            current_chapter_excerpt=current_chapter_excerpt,
            user_request=user_request,
            chapter_outline=chapter_outline,
            chapter_key_events=chapter_key_events,
            chapter_characters=chapter_characters,
        )

    def build_optimized(
        self,
        work_id: str,
        query: str = "",
        focus_characters: Optional[List[str]] = None,
        current_chapter_content: str = "",
        user_request: str = "",
        budget: int = 4000,
        db=None,
        memory_mgr=None,
        planner=None,
    ) -> Any:
        """
        使用 NarrativeContextEngine 构建预算优化的上下文。

        Args:
            work_id: 作品 ID
            query: 查询文本
            focus_characters: 关注的角色名列表
            current_chapter_content: 当前章节内容
            user_request: 用户请求
            budget: token 预算上限
            db: WorldStateDB 实例
            memory_mgr: CharacterMemoryManager 实例
            planner: HierarchicalPlanner 实例

        Returns:
            OptimizedContext 对象
        """
        from ..memory.narrative_context_engine import NarrativeContextEngine
        engine = NarrativeContextEngine(
            db=db, memory_mgr=memory_mgr, planner=planner,
        )
        return engine.build(
            work_id=work_id, query=query,
            focus_characters=focus_characters or [],
            current_chapter_content=current_chapter_content,
            user_request=user_request, budget=budget,
        )
