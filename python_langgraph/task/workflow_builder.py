"""
Workflow Builder - 工作流生成器
将任务计划转换为可执行的 DAG（有向无环图）
"""

from typing import Dict, List, Optional, Any, Set, Callable
from dataclasses import dataclass, field
from enum import Enum

from .task_planner import TaskPlan, Task, TaskStatus


class NodeType(Enum):
    """节点类型"""
    TASK = "task"
    CONDITION = "condition"
    PARALLEL = "parallel"
    SEQUENCE = "sequence"


@dataclass
class WorkflowNode:
    """工作流节点"""
    id: str
    node_type: str
    task: Optional[Task] = None
    children: List[str] = field(default_factory=list)
    condition: Optional[Callable] = None
    parallel: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "node_type": self.node_type,
            "task": self.task.to_dict() if self.task else None,
            "children": self.children,
            "parallel": self.parallel,
        }


@dataclass
class WorkflowEdge:
    """工作流边"""
    source: str
    target: str
    condition: Optional[str] = None  # 条件表达式

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "condition": self.condition,
        }


@dataclass
class WorkflowGraph:
    """工作流图"""
    id: str
    name: str
    nodes: Dict[str, WorkflowNode] = field(default_factory=dict)
    edges: List[WorkflowEdge] = field(default_factory=list)
    entry_node: Optional[str] = None
    exit_nodes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "nodes": {k: v.to_dict() for k, v in self.nodes.items()},
            "edges": [e.to_dict() for e in self.edges],
            "entry_node": self.entry_node,
            "exit_nodes": self.exit_nodes,
        }


@dataclass
class ExecutionLayer:
    """执行层（同一层可并行执行）"""
    layer_index: int
    node_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "layer_index": self.layer_index,
            "node_ids": self.node_ids,
        }


class WorkflowBuilder:
    """
    工作流生成器

    职责：
    1. 将任务计划转换为 DAG
    2. 检测循环依赖
    3. 生成执行层（并行优化）
    4. 提供执行顺序
    """

    def __init__(self):
        pass

    def build(self, plan: TaskPlan) -> WorkflowGraph:
        """
        将任务计划构建为工作流图

        Args:
            plan: 任务计划

        Returns:
            WorkflowGraph 工作流图
        """
        graph = WorkflowGraph(
            id=f"workflow_{plan.id}",
            name=f"Workflow for {plan.intent}",
        )

        # 1. 为每个任务创建节点
        task_to_node = {}
        for task in plan.tasks:
            node = WorkflowNode(
                id=f"node_{task.id}",
                node_type=NodeType.TASK.value,
                task=task,
            )
            graph.nodes[node.id] = node
            task_to_node[task.id] = node.id

        # 2. 根据依赖关系创建边
        for task in plan.tasks:
            node_id = task_to_node[task.id]
            for dep_id in task.dependencies:
                if dep_id in task_to_node:
                    source_id = task_to_node[dep_id]
                    edge = WorkflowEdge(source=source_id, target=node_id)
                    graph.edges.append(edge)

        # 3. 确定入口和出口节点
        graph.entry_node = self._find_entry_node(graph)
        graph.exit_nodes = self._find_exit_nodes(graph)

        # 4. 检测循环依赖
        if self._has_cycle(graph):
            raise ValueError("检测到循环依赖，无法构建工作流")

        return graph

    def _find_entry_node(self, graph: WorkflowGraph) -> Optional[str]:
        """找到入口节点（没有入边的节点）"""
        incoming = set()
        for edge in graph.edges:
            incoming.add(edge.target)

        for node_id in graph.nodes:
            if node_id not in incoming:
                return node_id

        return None

    def _find_exit_nodes(self, graph: WorkflowGraph) -> List[str]:
        """找到出口节点（没有出边的节点）"""
        outgoing = set()
        for edge in graph.edges:
            outgoing.add(edge.source)

        exit_nodes = []
        for node_id in graph.nodes:
            if node_id not in outgoing:
                exit_nodes.append(node_id)

        return exit_nodes

    def _has_cycle(self, graph: WorkflowGraph) -> bool:
        """检测图中是否有环"""
        # 使用 DFS 检测环
        WHITE, GRAY, BLACK = 0, 1, 2
        color = {node_id: WHITE for node_id in graph.nodes}

        # 构建邻接表
        adj = {node_id: [] for node_id in graph.nodes}
        for edge in graph.edges:
            adj[edge.source].append(edge.target)

        def dfs(node_id: str) -> bool:
            color[node_id] = GRAY
            for neighbor in adj[node_id]:
                if color[neighbor] == GRAY:
                    return True  # 发现环
                if color[neighbor] == WHITE and dfs(neighbor):
                    return True
            color[node_id] = BLACK
            return False

        for node_id in graph.nodes:
            if color[node_id] == WHITE:
                if dfs(node_id):
                    return True

        return False

    def get_execution_layers(self, graph: WorkflowGraph) -> List[ExecutionLayer]:
        """
        获取执行层（拓扑排序 + 并行优化）

        同一层的节点可以并行执行

        Args:
            graph: 工作流图

        Returns:
            执行层列表
        """
        # 计算入度
        in_degree = {node_id: 0 for node_id in graph.nodes}
        for edge in graph.edges:
            in_degree[edge.target] += 1

        # 构建邻接表
        adj = {node_id: [] for node_id in graph.nodes}
        for edge in graph.edges:
            adj[edge.source].append(edge.target)

        # 拓扑排序（分层）
        layers = []
        remaining = set(graph.nodes.keys())

        while remaining:
            # 找到当前层（入度为0的节点）
            current_layer = [
                node_id for node_id in remaining
                if in_degree[node_id] == 0
            ]

            if not current_layer:
                break  # 不应该发生（已检测过环）

            layers.append(ExecutionLayer(
                layer_index=len(layers),
                node_ids=current_layer,
            ))

            # 移除当前层节点，更新入度
            for node_id in current_layer:
                remaining.remove(node_id)
                for neighbor in adj[node_id]:
                    in_degree[neighbor] -= 1

        return layers

    def get_execution_order(self, graph: WorkflowGraph) -> List[str]:
        """
        获取线性执行顺序

        Args:
            graph: 工作流图

        Returns:
            节点 ID 列表（执行顺序）
        """
        layers = self.get_execution_layers(graph)
        order = []
        for layer in layers:
            order.extend(layer.node_ids)
        return order

    def get_parallel_groups(self, graph: WorkflowGraph) -> List[List[str]]:
        """
        获取可并行执行的节点组

        Args:
            graph: 工作流图

        Returns:
            节点组列表（每组可并行）
        """
        layers = self.get_execution_layers(graph)
        return [layer.node_ids for layer in layers]

    def visualize(self, graph: WorkflowGraph) -> str:
        """
        生成可视化的 ASCII 图

        Args:
            graph: 工作流图

        Returns:
            ASCII 字符串
        """
        layers = self.get_execution_layers(graph)
        lines = []
        lines.append(f"Workflow: {graph.name}")
        lines.append("=" * 50)

        for layer in layers:
            lines.append(f"\nLayer {layer.layer_index}:")
            for node_id in layer.node_ids:
                node = graph.nodes[node_id]
                task_name = node.task.name if node.task else "unknown"
                lines.append(f"  └─ {task_name} ({node_id})")

        lines.append("\n" + "=" * 50)
        return "\n".join(lines)


def build_workflow_from_plan(plan: TaskPlan) -> WorkflowGraph:
    """便捷函数：从计划构建工作流"""
    builder = WorkflowBuilder()
    return builder.build(plan)


def get_execution_layers_from_plan(plan: TaskPlan) -> List[ExecutionLayer]:
    """便捷函数：从计划获取执行层"""
    builder = WorkflowBuilder()
    graph = builder.build(plan)
    return builder.get_execution_layers(graph)

