"""Static tool definition layer for Context OS."""

from __future__ import annotations

from typing import Dict, List

from .models import ContextLayer


class ToolDefinitionRegistry:
    """Return compact, stable tool definitions by execution stage."""

    def __init__(self) -> None:
        self._tools: Dict[str, List[str]] = {
            "chapter_writing": [
                "write_chapter: 生成章节正文，只消费已允许的上下文。",
                "check_consistency: 检查角色、世界观、时间线和逻辑一致性。",
                "update_memory: 章节完成后更新长期记忆。",
            ],
            "update_canon": [
                "read_canon_os: 读取 .novel/canon_os.json。",
                "write_canon_node: 写入隐藏真相/Canon 节点。",
                "update_reader_knowledge: 更新读者已知信息进度。",
                "update_character_knowledge: 更新角色认知边界。",
            ],
            "worldview_generation": [
                "read_public_worldview: 读取 worldviews.json 中公开世界观。",
                "write_public_worldview: 写入公开世界观文件。",
                "route_hidden_truth_to_canon_os: 将隐藏真相转交 Canon OS，不写入公开世界观。",
            ],
            "roles_generation": [
                "read_characters: 读取 characters.json。",
                "write_characters: 写入角色设定。",
                "respect_public_worldview: 角色能力与身份必须服从公开世界观。",
            ],
            "outline_generation": [
                "read_outline: 读取 outline.json。",
                "write_outline: 写入故事/章节大纲。",
                "ensure_timeline_ready: 需要时触发时间线补全。",
            ],
            "timeline_generation": [
                "read_timeline: 读取 timelines.json。",
                "write_timeline: 写入时间线事件。",
                "check_causality: 检查事件顺序与因果关系。",
            ],
            "planning": [
                "inspect_project_state: 检查当前作品资产是否齐备。",
                "build_goal_plan: 拆分目标链路。",
                "verify_constraints: 验证禁止动作和完成标准。",
            ],
            "default": [
                "read_context: 读取当前作品上下文。",
                "produce_structured_result: 返回可解析、可验证的结果。",
            ],
        }

    def get_layer(self, stage: str) -> ContextLayer:
        normalized = str(stage or "default").strip()
        tools = self._tools.get(normalized) or self._tools["default"]
        return ContextLayer(
            name="tool_definitions",
            content="工具定义：\n" + "\n".join(f"- {item}" for item in tools),
            priority=0,
            stable=True,
            discardable=False,
            source=f"tool_registry:{normalized}",
        )
