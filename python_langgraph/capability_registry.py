"""
CapabilityRegistry — 能力注册表，替代硬编码 if/elif 链

新能力无需修改 orchestrator，只需注册即可。
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Any, Callable, Awaitable


class CapabilityDomain(str, Enum):
    GENERATION = "generation"
    MODIFICATION = "modification"
    ANALYSIS = "analysis"
    MANAGEMENT = "management"
    DECISION = "decision"
    MEMORY = "memory"


@dataclass
class Capability:
    name: str
    domain: CapabilityDomain
    handler: Callable[..., Awaitable[Dict[str, Any]]]
    agent_type: str = "writer"
    task_names: List[str] = field(default_factory=list)
    version: str = "1.0.0"
    description: str = ""


class CapabilityRegistry:
    """通过 task_name 解析到 handler 的能力注册表"""

    def __init__(self):
        self._capabilities: Dict[str, Capability] = {}
        self._task_to_name: Dict[str, str] = {}

    def register(self, capability: Capability) -> None:
        self._capabilities[capability.name] = capability
        self._task_to_name[capability.name] = capability.name
        for alias in capability.task_names:
            self._task_to_name[alias] = capability.name

    def register_handler(
        self,
        name: str,
        handler: Callable[..., Awaitable[Dict[str, Any]]],
        domain: CapabilityDomain = CapabilityDomain.GENERATION,
        agent_type: str = "writer",
        task_names: Optional[List[str]] = None,
        version: str = "1.0.0",
        description: str = "",
    ) -> Capability:
        """Register a capability without constructing Capability manually."""
        capability = Capability(
            name=name,
            domain=domain,
            handler=handler,
            agent_type=agent_type,
            task_names=task_names or [],
            version=version,
            description=description,
        )
        self.register(capability)
        return capability

    def unregister(self, name: str) -> None:
        cap = self._capabilities.pop(name, None)
        if cap:
            for alias in [name] + cap.task_names:
                self._task_to_name.pop(alias, None)

    def resolve(self, task_name: str) -> Optional[Capability]:
        name = self._task_to_name.get(task_name)
        return self._capabilities.get(name) if name else None

    def get_handler(self, task_name: str) -> Optional[Callable]:
        cap = self.resolve(task_name)
        return cap.handler if cap else None

    def list_by_domain(self, domain: CapabilityDomain) -> List[Capability]:
        return [c for c in self._capabilities.values() if c.domain == domain]

    def list_all(self) -> List[str]:
        return list(self._capabilities.keys())

    def has(self, task_name: str) -> bool:
        return task_name in self._task_to_name


# ---- 中文→英文任务名称规范化 ----

CHINESE_TO_ENGLISH: Dict[str, str] = {
    "写章节": "write_chapter", "续写": "write_chapter",
    "生成章节": "write_chapter", "写作": "write_chapter",
    "生成角色": "generate_roles", "创建角色": "generate_roles",
    "生成人物": "generate_roles", "人物设定": "generate_roles",
    "修改角色": "modify_roles", "调整角色": "modify_roles",
    "生成世界观": "generate_worldview", "世界设定": "generate_worldview",
    "生成时间线": "generate_timeline",
    "生成大纲": "generate_outline", "大纲": "generate_outline",
    "拆分大纲": "split_outline", "细纲": "split_outline",
    "生成剧情": "generate_plot", "剧情设计": "generate_plot",
    "改写": "rewrite_text", "重写": "rewrite_text", "润色": "rewrite_text",
    "总结章节": "summarize_chapter", "章节总结": "summarize_chapter",
    "检查一致性": "check_consistency", "一致性检查": "check_consistency",
    "扩写": "expand_content", "展开描写": "expand_content",
    "生成对话": "generate_dialogue", "写对话": "generate_dialogue",
    "生成标题": "generate_title", "取标题": "generate_title",
    "分析章节": "analyze_chapter", "章节分析": "analyze_chapter",
    "决定剧情": "decide_plot", "剧情决策": "decide_plot",
    "决定角色": "decide_characters", "角色决策": "decide_characters",
    "检查世界约束": "check_world_constraints",
    "验证时间线": "validate_timeline",
    "更新记忆": "update_memory",
    "更新状态": "update_state",
    "更新Canon": "update_canon",
    "完善隐藏世界观": "update_canon",
    "补充隐藏世界观": "update_canon",
    "隐藏世界观": "update_canon",
    "隐藏设定": "update_canon",
}


def normalize_task_name(task_name: str) -> str:
    return CHINESE_TO_ENGLISH.get(task_name, task_name)


# ---- 内置能力工厂 ----

def create_builtin_capabilities(orchestrator) -> List[Capability]:
    """创建所有内置能力，绑定到 orchestrator handler 方法"""
    return [
        Capability("write_chapter", CapabilityDomain.GENERATION,
                   orchestrator._task_write_chapter, "writer",
                   ["写章节", "续写", "生成章节", "写作"], description="续写/生成章节"),
        Capability("generate_roles", CapabilityDomain.GENERATION,
                   orchestrator._generation_service._task_generate_roles, "writer",
                   ["生成角色", "创建角色", "生成人物", "人物设定", "角色设定"], description="生成角色"),
        Capability("generate_worldview", CapabilityDomain.GENERATION,
                   orchestrator._generation_service._task_generate_worldview, "writer",
                   ["生成世界观", "世界设定", "完善世界观"], description="生成世界观"),
        Capability("update_canon", CapabilityDomain.MODIFICATION,
                   orchestrator._task_update_canon, "writer",
                   ["更新Canon", "完善隐藏世界观", "补充隐藏世界观", "隐藏世界观", "隐藏设定", "补充真相"], description="更新 Canon OS 隐藏设定"),
        Capability("generate_timeline", CapabilityDomain.GENERATION,
                   orchestrator._generation_service._task_generate_timeline, "writer",
                   ["生成时间线", "时间线"], description="生成时间线"),
        Capability("generate_outline", CapabilityDomain.GENERATION,
                   orchestrator._generation_service._task_generate_outline, "writer",
                   ["生成大纲", "大纲"], description="生成大纲"),
        Capability("generate_plot", CapabilityDomain.GENERATION,
                   orchestrator._generation_service._task_generate_plot, "plot",
                   ["生成剧情", "剧情设计"], description="生成剧情"),
        Capability("modify_roles", CapabilityDomain.MODIFICATION,
                   orchestrator._generation_service._task_modify_roles, "writer",
                   ["修改角色", "调整角色"], description="修改角色"),
        Capability("rewrite_text", CapabilityDomain.MODIFICATION,
                   orchestrator._generation_service._task_rewrite_text, "writer",
                   ["改写", "重写", "润色"], description="改写文本"),
        Capability("split_outline", CapabilityDomain.MODIFICATION,
                   orchestrator._generation_service._task_split_outline, "writer",
                   ["拆分大纲", "细纲"], description="拆分大纲"),
        Capability("expand_content", CapabilityDomain.MODIFICATION,
                   orchestrator._generation_service._task_generation, "writer",
                   ["扩写", "展开描写"], description="扩写内容"),
        Capability("generate_dialogue", CapabilityDomain.GENERATION,
                   orchestrator._generation_service._task_generation, "writer",
                   ["生成对话", "写对话"], description="生成对话"),
        Capability("generate_title", CapabilityDomain.GENERATION,
                   orchestrator._generation_service._task_generation, "writer",
                   ["生成标题", "取标题"], description="生成标题"),
        Capability("summarize_chapter", CapabilityDomain.ANALYSIS,
                   orchestrator._generation_service._task_summarize_chapter, "writer",
                   ["总结章节", "章节总结"], description="总结章节"),
        Capability("check_consistency", CapabilityDomain.ANALYSIS,
                   orchestrator._generation_service._task_check_consistency, "consistency",
                   ["检查一致性", "一致性检查"], description="检查一致性"),
        Capability("analyze_chapter", CapabilityDomain.ANALYSIS,
                   orchestrator._generation_service._task_generation, "writer",
                   ["分析章节", "章节分析"], description="分析章节"),
        Capability("decide_plot", CapabilityDomain.DECISION,
                   orchestrator._generation_service._task_decide_plot, "plot",
                   ["决定剧情", "剧情决策"], description="剧情决策"),
        Capability("decide_characters", CapabilityDomain.DECISION,
                   orchestrator._generation_service._task_decide_characters, "writer",
                   ["决定角色", "角色决策"], description="角色决策"),
        Capability("check_world_constraints", CapabilityDomain.DECISION,
                   orchestrator._generation_service._task_check_world_constraints, "world",
                   ["检查世界约束"], description="检查世界约束"),
        Capability("validate_timeline", CapabilityDomain.DECISION,
                   orchestrator._generation_service._task_validate_timeline, "world",
                   ["验证时间线"], description="验证时间线"),
        Capability("update_memory", CapabilityDomain.MEMORY,
                   orchestrator._generation_service._task_update_memory, "memory",
                   ["更新记忆"], description="更新记忆"),
        Capability("update_state", CapabilityDomain.MEMORY,
                   orchestrator._generation_service._task_update_state, "memory",
                   ["更新状态"], description="更新状态"),
    ]
