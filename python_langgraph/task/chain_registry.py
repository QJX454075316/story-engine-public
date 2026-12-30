"""Registry that classifies Python execution chains."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class ChainInfo:
    name: str
    module: str
    status: str
    responsibility: str
    write_policy: str = "normal"

    def to_dict(self) -> Dict[str, str]:
        return {
            "name": self.name,
            "module": self.module,
            "status": self.status,
            "responsibility": self.responsibility,
            "write_policy": self.write_policy,
        }


CHAINS: List[ChainInfo] = [
    ChainInfo(
        "Python CLI Main Chain",
        "python_langgraph.cli.app -> orchestrator -> chapter_pipeline",
        "canonical",
        "CLI 章节生成、预算、checkpoint、导出和作品管理主链路",
    ),
    ChainInfo(
        "Chapter Pipeline",
        "python_langgraph.chapter_pipeline",
        "canonical",
        "章节 preparation/planning/context/writing/postprocess 分阶段执行",
    ),
    ChainInfo(
        "Narrative Runtime Loop",
        "python_langgraph.task.runtime_loop",
        "experimental",
        "Observe/Think/Plan/Act/Reflect 自动循环，保留为实验链路",
    ),
    ChainInfo(
        "Smart Loop",
        "python_langgraph.task.smart_loop",
        "experimental",
        "多任务自动拆解循环，未作为 CLI 主链路",
    ),
    ChainInfo(
        "Autonomous Scheduler",
        "python_langgraph.autonomous_scheduler",
        "experimental",
        "自动调度器，适合后续长任务实验",
    ),
    ChainInfo(
        "workflow.py",
        "python_langgraph.workflow",
        "legacy_read_only",
        "旧版 LangGraph 兼容入口，不是当前 CLI 主链路；只保留读取/兼容说明",
        "read_only",
    ),
    ChainInfo(
        "ForeshadowEngine",
        "python_langgraph.world.foreshadow_engine",
        "legacy_read_only",
        "Canon OS 接管隐藏真相和线索生命周期后，该模块只作为历史数据兼容层",
        "read_only",
    ),
    ChainInfo(
        "SuspenseEngine",
        "python_langgraph.world.suspense_engine",
        "legacy_read_only",
        "Canon OS 管理揭示计划，SuspenseEngine 仅保留读者问题兼容查询",
        "read_only",
    ),
    ChainInfo(
        "agent_stdio",
        "python_langgraph.agent_stdio",
        "adapter",
        "外部进程/stdio API 适配层",
    ),
]


def get_chain_registry() -> List[Dict[str, str]]:
    return [chain.to_dict() for chain in CHAINS]


def format_chain_registry() -> str:
    lines = ["Python 链路分类"]
    for chain in CHAINS:
        lines.append(f"- [{chain.status}] {chain.name}: {chain.module}")
        lines.append(f"  {chain.responsibility}")
    return "\n".join(lines)
