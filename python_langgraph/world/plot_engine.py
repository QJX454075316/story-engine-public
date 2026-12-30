"""
剧情引擎 - 生成目标、冲突、事件，与世界观/时间线/角色联动
增强版：支持智能决策、张力曲线管理、爽点节奏控制
"""

import json
import uuid
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
from datetime import datetime
from enum import Enum

from ..core.llm import complete
from .story_state import StoryState, ArcStage, TensionTrend
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("world.plot_engine")



class ConflictType(Enum):
    """冲突类型"""
    RESOURCE = "resource"           # 资源争夺
    POWER_GAP = "power_gap"         # 实力差距
    REVENGE = "revenge"             # 复仇
    SECRET = "secret"               # 秘密揭露
    RELATIONSHIP = "relationship"   # 关系冲突
    IDEOLOGY = "ideology"           # 理念冲突
    SURVIVAL = "survival"           # 生存危机
    COMPETITION = "competition"     # 竞争对抗


@dataclass
class PlotEvent:
    """剧情事件"""
    id: str
    title: str
    description: str = ""
    characters: List[str] = field(default_factory=list)
    location: str = ""
    time: str = ""
    impact: Dict[str, str] = field(default_factory=dict)  # 角色 -> 影响
    completed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "characters": self.characters,
            "location": self.location,
            "time": self.time,
            "impact": self.impact,
            "completed": self.completed,
        }


@dataclass
class Plot:
    """剧情单元"""
    id: str
    title: str
    goal: str                           # 目标
    conflict: str                       # 冲突
    conflict_type: str = "resource"     # 冲突类型
    events: List[PlotEvent] = field(default_factory=list)
    difficulty: int = 5                 # 1-10 难度
    urgency: int = 5                    # 1-10 紧迫度
    status: str = "planning"            # planning/active/completed/abandoned
    tags: List[str] = field(default_factory=list)
    parent_id: Optional[str] = None     # 父剧情 ID（用于子剧情）
    chapter_ids: List[str] = field(default_factory=list)  # 关联章节

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "goal": self.goal,
            "conflict": self.conflict,
            "conflict_type": self.conflict_type,
            "events": [e.to_dict() for e in self.events],
            "difficulty": self.difficulty,
            "urgency": self.urgency,
            "status": self.status,
            "tags": self.tags,
            "parent_id": self.parent_id,
            "chapter_ids": self.chapter_ids,
        }


# 冲突模板库
CONFLICT_TEMPLATES = [
    {
        "type": "resource",
        "name": "资源争夺",
        "template": "{char}资源不足，需要争夺{resource}",
        "events": [
            {"title": "发现资源", "description": "{char}得知{resource}的存在"},
            {"title": "遭遇竞争", "description": "{char}遇到争夺{resource}的对手"},
            {"title": "冲突爆发", "description": "双方为{resource}发生冲突"},
            {"title": "结果揭晓", "description": "{char}争夺{resource}成功或失败"},
        ],
        "suitable_genres": ["玄幻", "仙侠", "都市", "科幻"],
    },
    {
        "type": "power_gap",
        "name": "实力差距",
        "template": "{char}实力不足，被{enemy}压制",
        "events": [
            {"title": "实力差距", "description": "{char}意识到与{enemy}的差距"},
            {"title": "受辱", "description": "{char}被{enemy}羞辱或压制"},
            {"title": "寻求突破", "description": "{char}寻找变强的方法"},
            {"title": "反击", "description": "{char}向{enemy}发起反击"},
        ],
        "suitable_genres": ["玄幻", "仙侠", "都市", "游戏"],
    },
    {
        "type": "revenge",
        "name": "复仇",
        "template": "{char}遇到仇人{enemy}",
        "events": [
            {"title": "仇人出现", "description": "{char}发现仇人{enemy}"},
            {"title": "回忆往事", "description": "{char}回忆与{enemy}的恩怨"},
            {"title": "情绪爆发", "description": "{char}情绪激动，难以自持"},
            {"title": "抉择", "description": "{char}选择出手或隐忍"},
        ],
        "suitable_genres": ["玄幻", "仙侠", "都市", "历史"],
    },
    {
        "type": "secret",
        "name": "秘密揭露",
        "template": "{char}发现隐藏秘密",
        "events": [
            {"title": "发现线索", "description": "{char}发现可疑线索"},
            {"title": "调查", "description": "{char}开始调查真相"},
            {"title": "遭遇阻碍", "description": "{char}的调查遇到阻碍"},
            {"title": "真相浮现", "description": "{char}揭开部分真相"},
        ],
        "suitable_genres": ["玄幻", "仙侠", "悬疑", "都市"],
    },
    {
        "type": "relationship",
        "name": "关系冲突",
        "template": "{char}与{target}关系出现裂痕",
        "events": [
            {"title": "矛盾产生", "description": "{char}与{target}产生误会或分歧"},
            {"title": "关系恶化", "description": "双方关系进一步恶化"},
            {"title": "抉择", "description": "{char}面临修复或放弃的选择"},
            {"title": "结果", "description": "关系修复或彻底破裂"},
        ],
        "suitable_genres": ["言情", "都市", "仙侠"],
    },
    {
        "type": "ideology",
        "name": "理念冲突",
        "template": "{char}与{target}理念不合",
        "events": [
            {"title": "分歧显现", "description": "{char}与{target}在关键问题上产生分歧"},
            {"title": "争论", "description": "双方就理念展开争论"},
            {"title": "决裂", "description": "{char}与{target}分道扬镳"},
            {"title": "各自道路", "description": "双方按各自理念行动"},
        ],
        "suitable_genres": ["玄幻", "仙侠", "历史", "科幻"],
    },
    {
        "type": "survival",
        "name": "生存危机",
        "template": "{char}面临生死危机",
        "events": [
            {"title": "危机降临", "description": "{char}遭遇致命威胁"},
            {"title": "挣扎求生", "description": "{char}在危机中挣扎"},
            {"title": "转机", "description": "{char}找到一线生机"},
            {"title": "突破", "description": "{char}化险为夷"},
        ],
        "suitable_genres": ["玄幻", "仙侠", "科幻", "悬疑"],
    },
    {
        "type": "competition",
        "name": "竞争对抗",
        "template": "{char}与{target}展开竞争",
        "events": [
            {"title": "竞争开始", "description": "{char}与{target}开始竞争"},
            {"title": "较量", "description": "双方展开较量"},
            {"title": "胜负", "description": "竞争结果揭晓"},
            {"title": "后续", "description": "竞争后的关系变化"},
        ],
        "suitable_genres": ["都市", "游戏", "玄幻"],
    },
]


@dataclass
class PlotEngine:
    """剧情引擎"""
    plots: Dict[str, Plot] = field(default_factory=dict)
    active_plot_id: Optional[str] = None

    def add_plot(self, plot: Plot) -> None:
        """添加剧情"""
        self.plots[plot.id] = plot

    def remove_plot(self, plot_id: str) -> bool:
        """移除剧情"""
        if plot_id in self.plots:
            del self.plots[plot_id]
            if self.active_plot_id == plot_id:
                self.active_plot_id = None
            return True
        return False

    def get_plot(self, plot_id: str) -> Optional[Plot]:
        """获取剧情"""
        return self.plots.get(plot_id)

    def set_active_plot(self, plot_id: str) -> bool:
        """设置当前活跃剧情"""
        if plot_id in self.plots:
            self.active_plot_id = plot_id
            return True
        return False

    def get_active_plot(self) -> Optional[Plot]:
        """获取当前活跃剧情"""
        if self.active_plot_id:
            return self.plots.get(self.active_plot_id)
        return None

    def get_plots_by_status(self, status: str) -> List[Plot]:
        """按状态获取剧情列表"""
        return [p for p in self.plots.values() if p.status == status]

    def get_plots_by_character(self, char_name: str) -> List[Plot]:
        """获取涉及指定角色的剧情"""
        result = []
        for plot in self.plots.values():
            for event in plot.events:
                if char_name in event.characters:
                    result.append(plot)
                    break
        return result

    def import_from_planner(self, planner, work_id: str) -> int:
        """
        从 HierarchicalPlanner 导入弧线数据。
        将层级弧线转换为 PlotEngine 的 Plot/PlotEvent 格式。
        """
        count = 0
        main_arcs = planner.get_arcs_by_level(work_id, "main")
        for arc in main_arcs:
            meta = arc.get("metadata", {})
            if isinstance(meta, str):
                meta = json.loads(meta)
            children = planner.get_arc_children(arc["id"])

            plot = Plot(
                id=arc["id"], title=arc["title"],
                goal=arc.get("description", "")[:200],
                conflict=meta.get("conflict_type", "resource"),
                conflict_type=meta.get("conflict_type", "resource"),
                difficulty=meta.get("difficulty", 5),
                urgency=meta.get("urgency", 5),
                status=arc.get("status", "planning"),
                tags=meta.get("tags", []),
                parent_id=arc.get("parent_id"),
            )

            for child in children:
                event = PlotEvent(
                    id=child["id"], title=child["title"],
                    description=child.get("description", ""),
                    completed=(child.get("status") == "completed"),
                )
                plot.events.append(event)

            self.add_plot(plot)
            count += 1
        return count

    def export_to_planner(self, planner, work_id: str) -> int:
        """
        将当前 PlotEngine 数据导出到 HierarchicalPlanner。
        每个 Plot 转换为主弧线，每个 PlotEvent 转换为章节弧线。
        """
        count = 0
        for plot in self.plots.values():
            arc = planner.create_arc(
                work_id=work_id, level="main", title=plot.title,
                description=f"目标: {plot.goal}\n冲突: {plot.conflict}",
                arc_order=0,
            )
            planner.db.update_arc(arc["id"], metadata=json.dumps({
                "conflict_type": plot.conflict_type,
                "difficulty": plot.difficulty,
                "urgency": plot.urgency,
                "tags": plot.tags,
                "source": "plot_engine_export",
            }, ensure_ascii=False))

            for i, event in enumerate(plot.events):
                planner.create_arc(
                    work_id=work_id, level="chapter",
                    title=event.title, parent_id=arc["id"],
                    description=event.description, arc_order=i,
                )
                count += 1
            count += 1
        return count

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plots": {k: v.to_dict() for k, v in self.plots.items()},
            "active_plot_id": self.active_plot_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlotEngine":
        engine = cls()
        for plot_id, plot_data in data.get("plots", {}).items():
            events = [
                PlotEvent(
                    id=e.get("id", ""),
                    title=e.get("title", ""),
                    description=e.get("description", ""),
                    characters=e.get("characters", []),
                    location=e.get("location", ""),
                    time=e.get("time", ""),
                    impact=e.get("impact", {}),
                    completed=e.get("completed", False),
                )
                for e in plot_data.get("events", [])
            ]
            plot = Plot(
                id=plot_data.get("id", plot_id),
                title=plot_data.get("title", ""),
                goal=plot_data.get("goal", ""),
                conflict=plot_data.get("conflict", ""),
                conflict_type=plot_data.get("conflict_type", "resource"),
                events=events,
                difficulty=plot_data.get("difficulty", 5),
                urgency=plot_data.get("urgency", 5),
                status=plot_data.get("status", "planning"),
                tags=plot_data.get("tags", []),
                parent_id=plot_data.get("parent_id"),
                chapter_ids=plot_data.get("chapter_ids", []),
            )
            engine.plots[plot.id] = plot
        engine.active_plot_id = data.get("active_plot_id")
        return engine


def get_conflict_template(conflict_type: str) -> Optional[Dict[str, Any]]:
    """获取冲突模板"""
    for template in CONFLICT_TEMPLATES:
        if template["type"] == conflict_type:
            return template
    return None


def get_suitable_conflict_types(genre: str) -> List[Dict[str, Any]]:
    """获取适合指定类型的冲突模板"""
    result = []
    for template in CONFLICT_TEMPLATES:
        suitable = template.get("suitable_genres", [])
        if genre in suitable or "其他" in suitable:
            result.append(template)
    return result


def generate_plot_from_template(
    template: Dict[str, Any],
    char_name: str,
    target_name: str = "",
    resource_name: str = "",
    location: str = "",
    difficulty: int = 5,
    urgency: int = 5,
) -> Plot:
    """从模板生成剧情"""
    plot_id = f"plot_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}"

    # 格式化冲突描述
    conflict_desc = template["template"].format(
        char=char_name,
        enemy=target_name or "对手",
        target=target_name or "对方",
        resource=resource_name or "资源",
    )

    # 生成事件
    events = []
    for i, evt in enumerate(template.get("events", [])):
        event_id = f"{plot_id}_e{i+1}"
        title = evt.get("title", "").format(
            char=char_name,
            enemy=target_name,
            target=target_name,
            resource=resource_name,
        )
        desc = evt.get("description", "").format(
            char=char_name,
            enemy=target_name or "对手",
            target=target_name or "对方",
            resource=resource_name or "资源",
        )
        events.append(PlotEvent(
            id=event_id,
            title=title,
            description=desc,
            characters=[char_name] + ([target_name] if target_name else []),
            location=location,
        ))

    return Plot(
        id=plot_id,
        title=conflict_desc[:50],  # 取前 50 字符作为标题
        goal=f"解决{template['name']}冲突",
        conflict=conflict_desc,
        conflict_type=template["type"],
        events=events,
        difficulty=difficulty,
        urgency=urgency,
        tags=[template["type"]],
    )


# ===== 增强版 Plot Agent =====

@dataclass
class PlotDecision:
    """剧情决策"""
    plot_id: str
    title: str
    description: str
    tension_target: int = 50
    stage: str = ArcStage.RISING_ACTION.value
    events: List[Dict[str, Any]] = field(default_factory=list)
    characters_involved: List[str] = field(default_factory=list)
    conflicts: List[str] = field(default_factory=list)
    reasoning: str = ""  # 决策理由

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plot_id": self.plot_id,
            "title": self.title,
            "description": self.description,
            "tension_target": self.tension_target,
            "stage": self.stage,
            "events": self.events,
            "characters_involved": self.characters_involved,
            "conflicts": self.conflicts,
            "reasoning": self.reasoning,
        }


class PlotAgent:
    """
    剧情引擎 Agent（增强版）

    职责：
    1. 基于当前状态决定剧情走向
    2. 张力曲线管理
    3. 爽点节奏控制
    4. 伏笔管理
    5. 冲突升级/降级
    """

    # 张力阈值配置
    TENSION_LOW = 30
    TENSION_HIGH = 80
    TENSION_CLIMAX = 90

    # 爽点间隔（章节）
    SATISFACTION_INTERVAL = 5

    def __init__(
        self,
        model_config: Optional[Dict[str, Any]] = None,
        plot_engine: Optional[PlotEngine] = None,
    ):
        self.model_config = model_config or {}
        self.plot_engine = plot_engine or PlotEngine()

    async def decide_next(
        self,
        story_state: StoryState,
        context: Optional[Dict[str, Any]] = None,
    ) -> PlotDecision:
        """
        决定下一个剧情走向

        Args:
            story_state: 故事状态
            context: 额外上下文

        Returns:
            PlotDecision 剧情决策
        """
        context = context or {}
        tension = story_state.tension
        stage = story_state.arc_stage

        # 1. 检查是否有活跃剧情
        active_plot = self.plot_engine.get_active_plot()
        if active_plot:
            return self._continue_active_plot(active_plot, story_state, context)

        # 2. 根据张力决定剧情类型
        if tension < self.TENSION_LOW:
            # 需要提升张力
            decision = await self._generate_rising_action(story_state, context)
        elif tension > self.TENSION_HIGH:
            # 需要高潮或缓解
            decision = await self._generate_climax_or_relief(story_state, context)
        else:
            # 正常发展
            decision = await self._generate_development(story_state, context)

        return decision

    def _continue_active_plot(
        self,
        plot: Plot,
        story_state: StoryState,
        context: Dict[str, Any],
    ) -> PlotDecision:
        """继续活跃剧情"""
        # 找到下一个未完成的事件
        next_event = None
        for event in plot.events:
            if not event.completed:
                next_event = event
                break

        if not next_event:
            # 所有事件完成，剧情结束
            plot.status = "completed"
            return PlotDecision(
                plot_id=plot.id,
                title=f"剧情完结：{plot.title}",
                description=f"剧情「{plot.title}」已完成，准备进入下一个剧情",
                tension_target=self._calculate_next_tension(story_state.tension, "complete"),
                stage=story_state.arc_stage,
                events=[],
                characters_involved=[],
                conflicts=[],
                reasoning="当前剧情已完成，准备过渡到新剧情",
            )

        return PlotDecision(
            plot_id=plot.id,
            title=next_event.title,
            description=next_event.description,
            tension_target=self._calculate_next_tension(story_state.tension, "continue"),
            stage=story_state.arc_stage,
            events=[e.to_dict() for e in plot.events if not e.completed],
            characters_involved=next_event.characters,
            conflicts=[plot.conflict],
            reasoning=f"继续推进剧情「{plot.title}」",
        )

    async def _generate_rising_action(
        self,
        story_state: StoryState,
        context: Dict[str, Any],
    ) -> PlotDecision:
        """生成上升剧情（提升张力）"""
        genre = context.get("novel_genre", "其他")
        protagonist = context.get("protagonist_name", "主角")

        # 获取适合的冲突类型
        conflict_types = get_suitable_conflict_types(genre)
        if not conflict_types:
            conflict_types = CONFLICT_TEMPLATES[:1]

        # 选择冲突类型（优先选择能提升张力的）
        template = conflict_types[0]

        # 生成新剧情
        plot = generate_plot_from_template(
            template,
            char_name=protagonist,
            target_name=context.get("antagonist_name", "对手"),
            difficulty=min(10, story_state.protagonist_power // 10 + 3),
            urgency=7,
        )

        # 添加到引擎
        self.plot_engine.add_plot(plot)
        self.plot_engine.set_active_plot(plot.id)

        return PlotDecision(
            plot_id=plot.id,
            title=plot.title,
            description=plot.conflict,
            tension_target=story_state.tension + 20,
            stage=ArcStage.RISING_ACTION.value,
            events=[e.to_dict() for e in plot.events],
            characters_involved=[protagonist],
            conflicts=[plot.conflict],
            reasoning=f"张力过低({story_state.tension})，生成新冲突提升张力",
        )

    async def _generate_climax_or_relief(
        self,
        story_state: StoryState,
        context: Dict[str, Any],
    ) -> PlotDecision:
        """生成高潮或缓解剧情"""
        tension = story_state.tension
        stage = story_state.arc_stage

        if tension >= self.TENSION_CLIMAX and stage != ArcStage.CLIMAX.value:
            # 进入高潮
            return PlotDecision(
                plot_id="climax",
                title="剧情高潮",
                description="冲突达到顶点，关键抉择时刻",
                tension_target=tension,
                stage=ArcStage.CLIMAX.value,
                events=[],
                characters_involved=[],
                conflicts=[],
                reasoning=f"张力达到高潮阈值({tension})，进入高潮阶段",
            )
        else:
            # 张力缓解
            return PlotDecision(
                plot_id="relief",
                title="剧情缓解",
                description="冲突暂时解决，角色获得喘息",
                tension_target=max(40, tension - 20),
                stage=ArcStage.FALLING_ACTION.value if stage == ArcStage.CLIMAX.value else stage,
                events=[],
                characters_involved=[],
                conflicts=[],
                reasoning=f"张力过高({tension})，需要缓解以避免读者疲劳",
            )

    async def _generate_development(
        self,
        story_state: StoryState,
        context: Dict[str, Any],
    ) -> PlotDecision:
        """生成发展剧情"""
        # 正常剧情发展
        tension_delta = 5 if story_state.tension_trend == TensionTrend.RISING.value else -5

        return PlotDecision(
            plot_id="development",
            title="剧情发展",
            description="继续推进故事发展",
            tension_target=story_state.tension + tension_delta,
            stage=story_state.arc_stage,
            events=[],
            characters_involved=[],
            conflicts=[],
            reasoning=f"正常剧情发展，张力趋势: {story_state.tension_trend}",
        )

    def _calculate_next_tension(self, current: int, action: str) -> int:
        """计算下一个张力目标"""
        if action == "complete":
            # 剧情完成，张力下降
            return max(30, current - 10)
        elif action == "continue":
            # 继续剧情，张力微升
            return min(90, current + 5)
        else:
            return current

    async def generate_plot_with_llm(
        self,
        story_state: StoryState,
        context: Dict[str, Any],
    ) -> PlotDecision:
        """使用 LLM 生成剧情决策"""
        system_prompt = """你是小说剧情设计师。请根据当前故事状态决定下一个剧情走向。

输出格式（JSON）：
{
  "title": "剧情标题",
  "description": "剧情描述",
  "tension_target": 60,
  "events": [
    {"title": "事件1", "description": "事件描述"}
  ],
  "reasoning": "决策理由"
}"""

        user_prompt = f"""【故事状态】
当前篇章: {story_state.current_arc or "未设置"}
剧情阶段: {story_state.arc_stage}
张力: {story_state.tension}/100
进度: {story_state.plot_progress * 100:.1f}%

【上下文】
类型: {context.get('novel_genre', '其他')}
主角: {context.get('protagonist_name', '未设置')}

请决定下一个剧情走向。"""

        try:
            response = complete(
                system=system_prompt,
                user=user_prompt,
                provider=self.model_config.get("provider", "openai_compatible"),
                api_key=self.model_config.get("api_key", ""),
                base_url=self.model_config.get("base_url", ""),
                model=self.model_config.get("model", "gpt-4o-mini"),
                temperature=0.7,
                proxy=self.model_config.get("proxy", ""),
            )

            data = self._extract_json(response)
            if data:
                return PlotDecision(
                    plot_id=f"llm_{uuid.uuid4().hex[:6]}",
                    title=data.get("title", "新剧情"),
                    description=data.get("description", ""),
                    tension_target=data.get("tension_target", 50),
                    stage=story_state.arc_stage,
                    events=data.get("events", []),
                    characters_involved=[],
                    conflicts=[],
                    reasoning=data.get("reasoning", ""),
                )
        except Exception as e:
            _logger.error(f"LLM error: {e}")

        # 回退到规则决策
        return await self.decide_next(story_state, context)

    def _extract_json(self, text: str) -> Optional[Dict[str, Any]]:
        from ..core.json_utils import extract_json
        return extract_json(text)

    def manage_foreshadowing(
        self,
        story_state: StoryState,
        chapter_content: str,
        work_path: str = "",
        canon=None,
    ) -> Dict[str, Any]:
        """Compatibility hook: delegate setup/payoff tracking to Canon OS."""
        from .foreshadow_engine import ForeshadowEngine
        engine = ForeshadowEngine(work_path=work_path, canon=canon)
        discovered = []
        for kw in ["伏笔","暗示","预兆","秘密","隐瞒","不详的预感"]:
            if kw in chapter_content:
                item = engine.plant(
                    "plot_setup",
                    f"关键词'{kw}'发现的伏笔",
                    story_state.chapter_count,
                    importance=3,
                )
                discovered.append({"id": item.id, "keyword": kw})
        ch = story_state.chapter_count
        engine.auto_update_status(ch)
        # Legacy mirror only; Canon OS setup_tasks are the source of truth.
        story_state.foreshadowing_ids = [f.id for f in engine._items.values() if f.status != "paid_off"]
        return {"new_foreshadowing":discovered,"resolved":[],
                "pending":story_state.foreshadowing_ids,
                "due":[{"id":f.id,"content":f.content} for f in engine.get_due_items(ch)],
                "overdue":[{"id":f.id,"content":f.content} for f in engine.get_overdue_items(ch)]}
