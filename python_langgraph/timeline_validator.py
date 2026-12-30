"""
Timeline Validator - 时间线验证器
检查事件是否与时间线一致，防止时间矛盾和因果问题
"""

import re
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime
from .core.logger import get_logger as _get_logger
_logger = _get_logger("timeline_validator")



class ValidationError(Enum):
    """验证错误类型"""
    TIME_ORDER = "time_order"           # 时间顺序错误
    CHARACTER_LOCATION = "character_location"  # 角色位置冲突
    CAUSALITY = "causality"             # 因果逻辑错误
    CHARACTER_STATE = "character_state"  # 角色状态不一致
    WORLD_STATE = "world_state"         # 世界状态不一致
    DUPLICATE_EVENT = "duplicate_event"  # 重复事件
    MISSING_PREREQUISITE = "missing_prerequisite"  # 缺少前置条件


@dataclass
class TimelineEvent:
    """时间线事件"""
    id: str
    title: str
    description: str = ""
    time: str = ""                      # 时间标记
    time_order: int = 0                 # 时间顺序（用于排序）
    characters: List[str] = field(default_factory=list)  # 涉及角色
    location: str = ""                  # 地点
    prerequisites: List[str] = field(default_factory=list)  # 前置事件 ID
    effects: Dict[str, Any] = field(default_factory=dict)  # 事件影响

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "time": self.time,
            "time_order": self.time_order,
            "characters": self.characters,
            "location": self.location,
            "prerequisites": self.prerequisites,
            "effects": self.effects,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TimelineEvent":
        return cls(
            id=data.get("id", ""),
            title=data.get("title", ""),
            description=data.get("description", ""),
            time=data.get("time", ""),
            time_order=data.get("time_order", 0),
            characters=data.get("characters", []),
            location=data.get("location", ""),
            prerequisites=data.get("prerequisites", []),
            effects=data.get("effects", {}),
        )


@dataclass
class ValidationResult:
    """验证结果"""
    valid: bool
    errors: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "suggestions": self.suggestions,
        }


@dataclass
class CharacterTimelineState:
    """角色时间线状态"""
    name: str
    current_location: str = ""
    last_seen_time: str = ""
    last_seen_order: int = 0
    state: Dict[str, Any] = field(default_factory=dict)


class TimelineValidator:
    """
    时间线验证器

    职责：
    1. 检查时间顺序一致性
    2. 检查角色位置冲突
    3. 检查因果逻辑
    4. 检查事件依赖
    """

    def __init__(self):
        self.events: Dict[str, TimelineEvent] = {}
        self.character_states: Dict[str, CharacterTimelineState] = {}
        self._event_order: List[str] = []  # 事件 ID 列表（按时间顺序）

    def load_timeline(self, timeline_data: List[Dict[str, Any]]) -> None:
        """
        加载时间线数据

        Args:
            timeline_data: 时间线事件列表
        """
        self.events.clear()
        self.character_states.clear()
        self._event_order.clear()

        for event_data in timeline_data:
            event = TimelineEvent.from_dict(event_data)
            self.events[event.id] = event

        # 按时间顺序排序
        self._event_order = sorted(
            self.events.keys(),
            key=lambda x: self.events[x].time_order
        )

        # 构建角色状态
        self._build_character_states()

        _logger.info(f"Loaded {len(self.events)} events")

    def _build_character_states(self) -> None:
        """从事件构建角色状态"""
        for event_id in self._event_order:
            event = self.events[event_id]
            for char_name in event.characters:
                if char_name not in self.character_states:
                    self.character_states[char_name] = CharacterTimelineState(
                        name=char_name,
                        current_location=event.location,
                        last_seen_time=event.time,
                        last_seen_order=event.time_order,
                    )
                else:
                    state = self.character_states[char_name]
                    state.current_location = event.location
                    state.last_seen_time = event.time
                    state.last_seen_order = event.time_order

    def validate_event(
        self,
        event: TimelineEvent,
        context: Optional[Dict[str, Any]] = None,
    ) -> ValidationResult:
        """
        验证单个事件

        Args:
            event: 待验证事件
            context: 额外上下文

        Returns:
            ValidationResult 验证结果
        """
        errors = []
        warnings = []
        suggestions = []

        # 1. 检查时间顺序
        time_errors = self._check_time_order(event)
        errors.extend(time_errors)

        # 2. 检查角色位置冲突
        location_errors = self._check_character_locations(event)
        errors.extend(location_errors)

        # 3. 检查因果依赖
        causal_errors = self._check_causality(event)
        errors.extend(causal_errors)

        # 4. 检查重复事件
        duplicate_warnings = self._check_duplicate(event)
        warnings.extend(duplicate_warnings)

        # 5. 生成建议
        suggestions = self._generate_suggestions(event, errors)

        return ValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            suggestions=suggestions,
        )

    def _check_time_order(self, event: TimelineEvent) -> List[Dict[str, Any]]:
        """检查时间顺序"""
        errors = []

        # 检查是否有时间标记
        if not event.time and not event.time_order:
            return [{
                "type": ValidationError.TIME_ORDER.value,
                "message": f"事件 '{event.title}' 缺少时间标记",
                "event_id": event.id,
            }]

        # 检查时间顺序是否合理
        for existing_id in self._event_order:
            existing = self.events[existing_id]
            if event.time_order < existing.time_order:
                # 检查是否有依赖关系
                if existing.id in event.prerequisites:
                    errors.append({
                        "type": ValidationError.TIME_ORDER.value,
                        "message": f"事件 '{event.title}' 依赖于 '{existing.title}'，但时间顺序相反",
                        "event_id": event.id,
                        "conflict_event_id": existing.id,
                    })

        return errors

    def _check_character_locations(self, event: TimelineEvent) -> List[Dict[str, Any]]:
        """检查角色位置冲突"""
        errors = []

        for char_name in event.characters:
            if char_name in self.character_states:
                state = self.character_states[char_name]

                # 如果角色上次出现的位置与当前位置不同
                if state.current_location and event.location:
                    if state.current_location != event.location:
                        # 检查时间间隔是否足够支持位置移动
                        time_gap = event.time_order - state.last_seen_order
                        if time_gap <= 1:
                            # 相邻事件中位置突变，可能是跳跃
                            errors.append({
                                "type": ValidationError.CHARACTER_LOCATION.value,
                                "message": f"角色 '{char_name}' 在相邻事件中从 '{state.current_location}' 移动到 '{event.location}'，可能需要过渡描写",
                                "event_id": event.id,
                                "character": char_name,
                                "from_location": state.current_location,
                                "to_location": event.location,
                            })
                        elif time_gap <= 3:
                            # 较短时间内的位置变化，发出提醒
                            pass  # 可以接受，不报错

        return errors

    def _check_causality(self, event: TimelineEvent) -> List[Dict[str, Any]]:
        """检查因果逻辑"""
        errors = []

        # 检查前置事件是否存在
        for prereq_id in event.prerequisites:
            if prereq_id not in self.events:
                errors.append({
                    "type": ValidationError.MISSING_PREREQUISITE.value,
                    "message": f"事件 '{event.title}' 的前置事件 '{prereq_id}' 不存在",
                    "event_id": event.id,
                    "missing_prerequisite": prereq_id,
                })

        # 检查前置事件是否在当前事件之前
        for prereq_id in event.prerequisites:
            if prereq_id in self.events:
                prereq = self.events[prereq_id]
                if prereq.time_order >= event.time_order:
                    errors.append({
                        "type": ValidationError.CAUSALITY.value,
                        "message": f"前置事件 '{prereq.title}' 必须在 '{event.title}' 之前发生",
                        "event_id": event.id,
                        "prerequisite_id": prereq_id,
                    })

        return errors

    def _check_duplicate(self, event: TimelineEvent) -> List[Dict[str, Any]]:
        """检查重复事件"""
        warnings = []

        for existing_id, existing in self.events.items():
            if existing.title == event.title and existing.id != event.id:
                warnings.append({
                    "type": ValidationError.DUPLICATE_EVENT.value,
                    "message": f"存在同名事件 '{event.title}'",
                    "event_id": event.id,
                    "duplicate_of": existing_id,
                })

        return warnings

    def _generate_suggestions(
        self,
        event: TimelineEvent,
        errors: List[Dict[str, Any]],
    ) -> List[str]:
        """生成修改建议"""
        suggestions = []

        for error in errors:
            error_type = error.get("type", "")

            if error_type == ValidationError.TIME_ORDER.value:
                suggestions.append("调整事件的时间顺序，确保依赖的事件先发生")

            elif error_type == ValidationError.CHARACTER_LOCATION.value:
                suggestions.append("添加角色移动的过渡描写")

            elif error_type == ValidationError.MISSING_PREREQUISITE.value:
                suggestions.append(f"添加缺失的前置事件 '{error.get('missing_prerequisite', '')}'")

            elif error_type == ValidationError.CAUSALITY.value:
                suggestions.append("检查事件的因果逻辑，确保前置条件满足")

        return suggestions

    def validate_chapter_time_anchor(
        self, chapter_content: str, plot_time: str
    ) -> List[Dict[str, Any]]:
        """F5 章级检查：正文时间标记与 plot_timeline 章级时间锚冲突（只告警）。"""
        from .world.timeline_truth import check_chapter_time_anchor_conflict

        return check_chapter_time_anchor_conflict(chapter_content, plot_time)

    def validate_chapter(
        self,
        chapter_content: str,
        chapter_time: str = "",
        chapter_order: int = 0,
    ) -> ValidationResult:
        """
        验证章节内容与时间线的一致性

        Args:
            chapter_content: 章节内容
            chapter_time: 章节时间
            chapter_order: 章节顺序

        Returns:
            ValidationResult 验证结果
        """
        errors = []
        warnings = []

        # 提取章节中的角色
        mentioned_chars = self._extract_characters(chapter_content)

        # 检查每个角色的状态
        for char_name in mentioned_chars:
            if char_name in self.character_states:
                state = self.character_states[char_name]

                # 检查角色是否应该在当前位置
                # 简化实现：只检查角色是否存在
                pass

        # 提取章节中的地点
        mentioned_locations = self._extract_locations(chapter_content)

        return ValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
        )

    def _extract_characters(self, text: str) -> List[str]:
        """从文本中提取角色名"""
        # 简化实现：匹配已知角色
        mentioned = []
        for char_name in self.character_states.keys():
            if char_name in text:
                mentioned.append(char_name)
        return mentioned

    def _extract_locations(self, text: str) -> List[str]:
        """从文本中提取地点"""
        # 简化实现
        return []

    def get_character_timeline(self, char_name: str) -> List[TimelineEvent]:
        """获取角色的完整时间线"""
        timeline = []
        for event_id in self._event_order:
            event = self.events[event_id]
            if char_name in event.characters:
                timeline.append(event)
        return timeline

    def get_events_at_time(self, time_order: int) -> List[TimelineEvent]:
        """获取特定时间点的所有事件"""
        return [
            self.events[event_id]
            for event_id in self._event_order
            if self.events[event_id].time_order == time_order
        ]

    def add_event(self, event: TimelineEvent) -> ValidationResult:
        """添加事件到时间线"""
        result = self.validate_event(event)

        if result.valid:
            self.events[event.id] = event
            self._event_order.append(event.id)
            self._event_order.sort(key=lambda x: self.events[x].time_order)

            # 更新角色状态
            for char_name in event.characters:
                if char_name not in self.character_states:
                    self.character_states[char_name] = CharacterTimelineState(
                        name=char_name,
                    )
                state = self.character_states[char_name]
                state.current_location = event.location
                state.last_seen_time = event.time
                state.last_seen_order = event.time_order

        return result

    def to_dict(self) -> Dict[str, Any]:
        """序列化"""
        return {
            "events": {k: v.to_dict() for k, v in self.events.items()},
            "event_order": self._event_order,
            "character_states": {k: {"name": v.name, "current_location": v.current_location} for k, v in self.character_states.items()},

        }
