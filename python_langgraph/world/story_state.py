"""
Story State Store - 故事状态机
管理小说运行时状态：剧情进度、张力、角色状态、世界状态等
"""

import os
import json
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("world.story_state")



class ArcStage(Enum):
    """剧情阶段（经典三幕式扩展）"""
    SETUP = "setup"                     # 开端：建立世界、角色、目标
    RISING_ACTION = "rising_action"      # 发展：冲突升级、障碍增加
    CLIMAX = "climax"                    # 高潮：最大冲突、关键抉择
    FALLING_ACTION = "falling_action"    # 回落：后果展现、收束线索
    RESOLUTION = "resolution"            # 结局：问题解决、新平衡


class TensionTrend(Enum):
    """张力趋势"""
    RISING = "rising"      # 上升
    FALLING = "falling"    # 下降
    STABLE = "stable"      # 稳定


@dataclass
class CharacterState:
    """角色运行时状态"""
    name: str
    power_level: int = 10           # 实力等级 1-100
    emotional_state: str = "平静"   # 当前情绪
    location: str = ""              # 当前位置
    active_goals: List[str] = field(default_factory=list)  # 当前目标
    recent_events: List[str] = field(default_factory=list)  # 最近经历的事件
    relationships_delta: Dict[str, int] = field(default_factory=dict)  # 关系变化累积

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "power_level": self.power_level,
            "emotional_state": self.emotional_state,
            "location": self.location,
            "active_goals": self.active_goals,
            "recent_events": self.recent_events,
            "relationships_delta": self.relationships_delta,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CharacterState":
        return cls(
            name=data.get("name", ""),
            power_level=data.get("power_level", 10),
            emotional_state=data.get("emotional_state", "平静"),
            location=data.get("location", ""),
            active_goals=data.get("active_goals", []),
            recent_events=data.get("recent_events", []),
            relationships_delta=data.get("relationships_delta", {}),
        )


@dataclass
class StoryState:
    """
    故事运行时状态
    这是小说的"运行时状态机"，不是数据库
    """
    work_id: str

    # ===== 剧情状态 =====
    current_arc: str = ""                    # 当前篇章名称
    arc_stage: str = ArcStage.SETUP.value    # 当前阶段
    plot_progress: float = 0.0               # 总体进度 0-1

    # ===== 张力系统 =====
    tension: int = 50                        # 当前张力 0-100
    tension_trend: str = TensionTrend.STABLE.value  # 张力趋势
    tension_history: List[int] = field(default_factory=list)  # 张力历史（最近10章）

    # ===== 角色状态 =====
    protagonist_id: str = ""                 # 主角 ID
    protagonist_power: int = 10              # 主角实力
    antagonist_id: str = ""                  # 主要反派 ID
    antagonist_power: int = 50               # 反派实力
    character_states: Dict[str, CharacterState] = field(default_factory=dict)  # 角色状态映射

    # ===== 世界状态 =====
    world_state: Dict[str, Any] = field(default_factory=dict)  # 世界状态（阵营、资源等）
    active_factions: List[str] = field(default_factory=list)   # 活跃阵营

    # ===== 活跃元素 =====
    active_plot_id: Optional[str] = None     # 当前活跃剧情 ID
    active_conflict_ids: List[str] = field(default_factory=list)  # 活跃冲突
    pending_events: List[str] = field(default_factory=list)       # 待处理事件
    foreshadowing_ids: List[str] = field(default_factory=list)    # 兼容镜像；主状态在 Canon OS setup_tasks

    # ===== 章节追踪 =====
    last_chapter_id: Optional[str] = None
    last_chapter_summary: str = ""
    chapter_count: int = 0

    # ===== 自主决策追踪 =====
    active_goal_ids: List[str] = field(default_factory=list)
    last_scheduler_run: Optional[str] = None
    autonomous_mode: bool = False
    goal_progress_summary: str = ""
    conflict_status_summary: str = ""

    # ===== 元数据 =====
    created_at: str = ""
    last_updated: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().isoformat()
        if not self.last_updated:
            self.last_updated = datetime.now().isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "work_id": self.work_id,
            "current_arc": self.current_arc,
            "arc_stage": self.arc_stage,
            "plot_progress": self.plot_progress,
            "tension": self.tension,
            "tension_trend": self.tension_trend,
            "tension_history": self.tension_history,
            "protagonist_id": self.protagonist_id,
            "protagonist_power": self.protagonist_power,
            "antagonist_id": self.antagonist_id,
            "antagonist_power": self.antagonist_power,
            "character_states": {k: v.to_dict() for k, v in self.character_states.items()},
            "world_state": self.world_state,
            "active_factions": self.active_factions,
            "active_plot_id": self.active_plot_id,
            "active_conflict_ids": self.active_conflict_ids,
            "pending_events": self.pending_events,
            "foreshadowing_ids": self.foreshadowing_ids,
            "last_chapter_id": self.last_chapter_id,
            "last_chapter_summary": self.last_chapter_summary,
            "chapter_count": self.chapter_count,
            "active_goal_ids": self.active_goal_ids,
            "last_scheduler_run": self.last_scheduler_run,
            "autonomous_mode": self.autonomous_mode,
            "goal_progress_summary": self.goal_progress_summary,
            "conflict_status_summary": self.conflict_status_summary,
            "created_at": self.created_at,
            "last_updated": self.last_updated,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StoryState":
        character_states = {
            k: CharacterState.from_dict(v)
            for k, v in data.get("character_states", {}).items()
        }
        return cls(
            work_id=data.get("work_id", ""),
            current_arc=data.get("current_arc", ""),
            arc_stage=data.get("arc_stage", ArcStage.SETUP.value),
            plot_progress=data.get("plot_progress", 0.0),
            tension=data.get("tension", 50),
            tension_trend=data.get("tension_trend", TensionTrend.STABLE.value),
            tension_history=data.get("tension_history", []),
            protagonist_id=data.get("protagonist_id", ""),
            protagonist_power=data.get("protagonist_power", 10),
            antagonist_id=data.get("antagonist_id", ""),
            antagonist_power=data.get("antagonist_power", 50),
            character_states=character_states,
            world_state=data.get("world_state", {}),
            active_factions=data.get("active_factions", []),
            active_plot_id=data.get("active_plot_id"),
            active_conflict_ids=data.get("active_conflict_ids", []),
            pending_events=data.get("pending_events", []),
            foreshadowing_ids=data.get("foreshadowing_ids", []),
            last_chapter_id=data.get("last_chapter_id"),
            last_chapter_summary=data.get("last_chapter_summary", ""),
            chapter_count=data.get("chapter_count", 0),
            active_goal_ids=data.get("active_goal_ids", []),
            last_scheduler_run=data.get("last_scheduler_run"),
            autonomous_mode=data.get("autonomous_mode", False),
            goal_progress_summary=data.get("goal_progress_summary", ""),
            conflict_status_summary=data.get("conflict_status_summary", ""),
            created_at=data.get("created_at", ""),
            last_updated=data.get("last_updated", ""),
        )


class StoryStateStore:
    """
    故事状态存储管理器
    负责状态的持久化和检索
    """

    def __init__(self, work_id: str, storage_dir: Optional[str] = None):
        self.work_id = work_id
        self.storage_dir = storage_dir or self._get_default_storage_dir()
        self._state: Optional[StoryState] = None

    def _get_default_storage_dir(self) -> str:
        """获取默认存储目录"""
        user_data = os.environ.get("ELECTRON_USER_DATA")
        if user_data:
            return os.path.join(user_data, "story_states")
        return os.path.join(os.path.expanduser("~"), ".ai-novel-agent", "story_states")

    def _get_state_file_path(self) -> str:
        """获取状态文件路径"""
        return os.path.join(self.storage_dir, f"{self.work_id}_state.json")

    def load(self) -> StoryState:
        """加载状态"""
        if self._state is not None:
            return self._state

        file_path = self._get_state_file_path()

        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._state = StoryState.from_dict(data)
                _logger.info(f"Loaded state for work: {self.work_id}")
            except Exception as e:
                _logger.error(f"Failed to load state: {e}, creating new")
                self._state = StoryState(work_id=self.work_id)
        else:
            self._state = StoryState(work_id=self.work_id)

        return self._state

    def save(self) -> None:
        """保存状态"""
        if self._state is None:
            return

        os.makedirs(self.storage_dir, exist_ok=True)
        file_path = self._get_state_file_path()

        self._state.last_updated = datetime.now().isoformat()

        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(self._state.to_dict(), f, ensure_ascii=False, indent=2)

        _logger.info(f"Saved state for work: {self.work_id}")

    def get_state(self) -> StoryState:
        """获取当前状态"""
        if self._state is None:
            return self.load()
        return self._state

    def update(self, **kwargs) -> None:
        """更新状态字段"""
        state = self.get_state()
        for key, value in kwargs.items():
            if hasattr(state, key):
                setattr(state, key, value)
        self.save()

    # ===== 便捷方法 =====

    def update_tension(self, new_tension: int) -> None:
        """更新张力"""
        state = self.get_state()

        # 计算趋势
        old_tension = state.tension
        if new_tension > old_tension + 5:
            trend = TensionTrend.RISING.value
        elif new_tension < old_tension - 5:
            trend = TensionTrend.FALLING.value
        else:
            trend = TensionTrend.STABLE.value

        # 更新历史
        history = state.tension_history[-9:] + [new_tension]

        self.update(
            tension=max(0, min(100, new_tension)),
            tension_trend=trend,
            tension_history=history,
        )

    def advance_stage(self) -> None:
        """推进到下一阶段"""
        state = self.get_state()
        stages = list(ArcStage)
        current_idx = 0
        for i, s in enumerate(stages):
            if s.value == state.arc_stage:
                current_idx = i
                break

        if current_idx < len(stages) - 1:
            next_stage = stages[current_idx + 1].value
            self.update(arc_stage=next_stage)
            _logger.info(f"Advanced to stage: {next_stage}")

    def update_character_state(
        self,
        char_name: str,
        power_delta: int = 0,
        emotion: Optional[str] = None,
        location: Optional[str] = None,
        event: Optional[str] = None,
    ) -> None:
        """更新角色状态"""
        state = self.get_state()

        if char_name not in state.character_states:
            state.character_states[char_name] = CharacterState(name=char_name)

        char_state = state.character_states[char_name]

        # 更新实力
        if power_delta != 0:
            char_state.power_level = max(1, min(100, char_state.power_level + power_delta))

        # 更新情绪
        if emotion:
            char_state.emotional_state = emotion

        # 更新位置
        if location:
            char_state.location = location

        # 添加事件
        if event:
            char_state.recent_events = (char_state.recent_events[-4:] + [event])

        # 如果是主角/反派，更新全局实力
        if char_name == state.protagonist_id:
            state.protagonist_power = char_state.power_level
        elif char_name == state.antagonist_id:
            state.antagonist_power = char_state.power_level

        self.save()

    def add_pending_event(self, event_id: str) -> None:
        """添加待处理事件"""
        state = self.get_state()
        if event_id not in state.pending_events:
            state.pending_events.append(event_id)
            self.save()

    def remove_pending_event(self, event_id: str) -> None:
        """移除待处理事件"""
        state = self.get_state()
        if event_id in state.pending_events:
            state.pending_events.remove(event_id)
            self.save()

    def add_foreshadowing(self, item) -> None:
        """Compatibility mirror; Canon OS is the source of truth."""
        fid = item.get("id", item) if isinstance(item, dict) else item
        state = self.get_state()
        if isinstance(fid, str) and fid not in state.foreshadowing_ids:
            state.foreshadowing_ids.append(fid); self.save()

    def resolve_foreshadowing(self, item) -> None:
        """Compatibility mirror; Canon OS is the source of truth."""
        fid = item.get("id", item) if isinstance(item, dict) else item
        state = self.get_state()
        if isinstance(fid, str) and fid in state.foreshadowing_ids:
            state.foreshadowing_ids.remove(fid); self.save()

    def after_chapter_written(
        self,
        chapter_id: str,
        chapter_summary: str,
        tension_change: int = 0,
    ) -> None:
        """章节写入后更新状态"""
        state = self.get_state()

        # 更新张力
        new_tension = state.tension + tension_change
        self.update_tension(new_tension)

        # 更新章节信息
        self.update(
            last_chapter_id=chapter_id,
            last_chapter_summary=chapter_summary,
            chapter_count=state.chapter_count + 1,
            plot_progress=min(1.0, state.plot_progress + 0.02),  # 每章约 2% 进度
        )

    def get_summary(self) -> Dict[str, Any]:
        """获取状态摘要（用于显示）"""
        state = self.get_state()
        return {
            "篇章": state.current_arc or "未设置",
            "阶段": state.arc_stage,
            "进度": f"{state.plot_progress * 100:.1f}%",
            "张力": state.tension,
            "张力趋势": state.tension_trend,
            "主角实力": state.protagonist_power,
            "反派实力": state.antagonist_power,
            "章节数": state.chapter_count,
            "待处理事件": len(state.pending_events),
            "Canon伏笔镜像": len(state.foreshadowing_ids),
        }
