"""LLM-first task planning —— 把「理解用户要什么」从分类问题改成决策问题。

背景（v8 P1）
-------------
v7.x 的 ``SmartLoop._decompose_tasks`` 是一条六级回退链：

    1 语义包 requires_planning
    2 decision_packet 生成任务
    3 intent_decision 规则任务
    4 manage_chapters 硬编码分支
    5 正则结构意图
    6 模型自由分解   ← 兜底

前五级都是结构化判据，模型排在最后。结果是**最模糊、最需要理解力的输入，
恰好走最靠后的兜底路径**，这就是「意图识别不如 Claude Code」的结构性原因：
Claude Code 每轮都先问模型（选工具 + 填参数 + 看结果再决定），而这里先信任规则。

本模块把顺序翻过来：

    模型看能力目录 → 输出带依赖的任务序列 → 规则只做否决

规则并没有被削弱——它从「前置判据」变成「守门员」，复用执行侧已有的
``SmartLoop._task_contract_violation``（资产范围 / 只读约束 / 禁止覆盖）+ 本模块
``validate_plan`` 的结构校验。副作用防线一条没少。

三档模式（取 ``context["planner_mode"]``，其次 ``model_config["planner_mode"]``）
------------------------------------------------------------------------------
``rules``   原六级回退，行为与 v7.9 完全一致（**默认值**，不改存量行为）
``shadow``  仍返回 rules 的结果，但同时算一遍 LLM 计划并记录差异，用于取证对比
``llm``     LLM 先行；LLM 失败/输出非法时自动回落 rules（安全网）

为什么默认 rules
----------------
小说生成是强副作用域（写章节、删章节、改设定），错一次的代价远高于多问一句。
所以在 shadow 模式积累出「LLM 计划确实更准」的证据之前，不改变生产行为。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from ..core.json_utils import extract_json
from ..core.logger import get_logger
from ..intent.capability_registry import CAPABILITIES
from .smart_loop_types import LoopTask

_logger = get_logger("task.llm_planner")


PLANNER_MODES = ("rules", "shadow", "llm")
DEFAULT_PLANNER_MODE = "rules"

# 单次规划的任务上限：超过这个数，多半是模型在臆造步骤，直接判非法。
MAX_PLAN_TASKS = 20


@dataclass
class PlanDecision:
    """LLM 规划结果 + 被判非法的条目。"""

    tasks: List[LoopTask] = field(default_factory=list)
    rejected: List[Dict[str, Any]] = field(default_factory=list)
    raw: str = ""
    error: str = ""
    source: str = "llm"

    @property
    def ok(self) -> bool:
        return bool(self.tasks) and not self.error

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "task_count": len(self.tasks),
            "intents": [t.intent for t in self.tasks],
            "descriptions": [t.description for t in self.tasks],
            "dependencies": [list(t.dependencies) for t in self.tasks],
            "rejected": list(self.rejected),
            "error": self.error,
        }


def normalize_mode(value: Any) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in PLANNER_MODES else DEFAULT_PLANNER_MODE


# ================================================================
# 能力目录 —— 给模型看的「工具表」
# ================================================================

def capability_catalog() -> str:
    """把 CAPABILITIES 渲染成模型可读的能力目录。

    刻意保留 ``is_side_effect`` 标注：让模型自己知道哪些动作会改数据，
    这比事后拦截更能减少越权规划。
    """
    lines: List[str] = []
    for cap in CAPABILITIES.values():
        tag = "会改数据" if cap.is_side_effect else "只读"
        lines.append(f"- {cap.id}（{tag}）：{cap.description}")
    return "\n".join(lines)


def build_plan_prompts(
    user_message: str,
    context: Optional[Dict[str, Any]] = None,
    goal: Any = None,
) -> Tuple[str, str]:
    """构造规划用的 system / user 提示。

    关键约束：
    - description 必须保留用户原话里的所有限定（章节号、视角、字数、禁忌），
      因为下游执行侧只把 description 当用户指令传下去，丢掉就找不回来。
    - 不许臆造能力目录以外的 intent。
    """
    system = (
        "你是小说写作系统的任务规划器。给定用户的一句话，规划出要执行的任务序列。\n\n"
        "规则：\n"
        "1. 只使用「可用能力」里列出的 id，不要发明新 id。\n"
        "2. 每步的 description 必须完整保留用户原话中的限定条件"
        "（第几章、人称视角、字数、语气、禁忌等）。下游只靠 description 执行。\n"
        "3. 不要臆造用户没要求的步骤。用户只说一件事，就只规划一个任务。\n"
        "4. 有先后依赖的步（如先建设定再写正文），用 depends_on 指向前面步骤的 id。\n"
        "5. 顺序很重要：设定类（世界观→角色→时间线→大纲）先于内容类（章节→检查）。\n"
        "6. 只返回 JSON，不要任何解释文字。"
    )

    parts = ["可用能力：", capability_catalog(), "", f"用户输入：{user_message}"]

    ctx = context or {}
    hints: List[str] = []
    for key, label in (
        ("novel_title", "当前作品"),
        ("novel_genre", "题材"),
        ("chapter_title", "当前章节"),
    ):
        value = str(ctx.get(key) or "").strip()
        if value:
            hints.append(f"{label}：{value}")
    if hints:
        parts.extend(["", "上下文：", *hints])

    goal_type = str(getattr(goal, "goal_type", "") or "").strip()
    if goal_type:
        parts.extend(["", f"目标类型（参考，不必拘泥）：{goal_type}"])

    parts.extend([
        "",
        "返回 JSON 格式：",
        '{"tasks": [{"id": "t1", "intent": "能力id", "description": "这一步要做什么",'
        ' "depends_on": []}]}',
    ])
    return system, "\n".join(parts)


# ================================================================
# 解析 + 规则守门
# ================================================================

def parse_plan(raw: str) -> Tuple[List[Dict[str, Any]], str]:
    """从模型输出里取出 tasks 列表。返回 (items, error)。"""
    if not str(raw or "").strip():
        return [], "empty_response"
    data = extract_json(raw)
    if data is None:
        return [], "unparseable_json"
    if isinstance(data, dict):
        items = data.get("tasks")
    elif isinstance(data, list):
        items = data
    else:
        items = None
    if not isinstance(items, list):
        return [], "tasks_not_a_list"
    return [item for item in items if isinstance(item, dict)], ""


def _fallback_description(intent: str) -> str:
    cap = CAPABILITIES.get(intent)
    return cap.description if cap else intent


def validate_plan(
    items: List[Dict[str, Any]],
    user_message: str,
) -> Tuple[List[LoopTask], List[Dict[str, Any]]]:
    """把模型给的条目转成 LoopTask，同时做结构守门。

    守门只做「结构合法性」，不做「语义对不对」——语义判断归模型。
    这与执行侧的 ``_task_contract_violation`` 分工一致：
    这里挡格式错误与越界能力，那里挡资产越权与只读违约。

    返回 (tasks, rejected)；rejected 逐条记录原因，便于 shadow 模式取证。
    """
    tasks: List[LoopTask] = []
    rejected: List[Dict[str, Any]] = []

    if len(items) > MAX_PLAN_TASKS:
        rejected.append({
            "reason": "too_many_tasks",
            "count": len(items),
            "limit": MAX_PLAN_TASKS,
        })
        return [], rejected

    seen_ids: Dict[str, str] = {}   # 原始 id -> task id
    used_ids: set = set()

    for index, item in enumerate(items):
        raw_id = str(item.get("id") or f"t{index + 1}").strip()
        intent = str(item.get("intent") or "").strip().lower()

        if not intent:
            rejected.append({"id": raw_id, "reason": "missing_intent"})
            continue
        if intent not in CAPABILITIES:
            # 不猜、不映射到 creative_edit：越界能力就是越界，交给人看
            rejected.append({"id": raw_id, "intent": intent, "reason": "unknown_capability"})
            continue
        if raw_id in seen_ids:
            rejected.append({"id": raw_id, "intent": intent, "reason": "duplicate_id"})
            continue

        task_id = f"task_{raw_id}_{index + 1}"
        while task_id in used_ids:
            task_id = f"{task_id}_x"
        used_ids.add(task_id)

        description = str(item.get("description") or "").strip() or _fallback_description(intent)
        raw_deps = item.get("depends_on") or []
        if not isinstance(raw_deps, list):
            raw_deps = []
        dependencies: List[str] = []
        dropped_deps: List[str] = []
        for dep in raw_deps:
            dep_key = str(dep).strip()
            # 只认「已出现过的前序 id」。自依赖若先登记后解析会被自己命中，
            # 形成一个永远等不到的任务，所以登记必须放在依赖解析之后。
            if dep_key in seen_ids:
                dependencies.append(seen_ids[dep_key])
            else:
                dropped_deps.append(dep_key)

        seen_ids[raw_id] = task_id

        tasks.append(LoopTask(
            id=task_id,
            intent=intent,
            description=description,
            priority=index + 1,
            dependencies=dependencies,
        ))
        if dropped_deps:
            rejected.append({
                "id": raw_id,
                "reason": "dropped_unknown_dependency",
                "dependencies": dropped_deps,
            })

    return tasks, rejected


# ================================================================
# 规划入口
# ================================================================

async def plan_tasks(
    llm_call: Callable[[str, str], Awaitable[str]],
    user_message: str,
    context: Optional[Dict[str, Any]] = None,
    goal: Any = None,
) -> PlanDecision:
    """让模型直接规划任务序列。任何异常都收敛成 PlanDecision.error，不抛出。

    调用方（``_decompose_tasks``）据此决定是否回落规则链。
    """
    if not str(user_message or "").strip():
        return PlanDecision(error="empty_user_message")

    system, user = build_plan_prompts(user_message, context, goal)
    try:
        raw = await llm_call(system, user)
    except Exception as exc:  # noqa: BLE001 - 规划失败必须可回落
        _logger.warning(f"LLM planning failed, caller should fall back to rules: {exc}")
        return PlanDecision(error=f"llm_error: {exc}")

    items, parse_error = parse_plan(raw)
    if parse_error:
        _logger.info(f"LLM plan unparseable ({parse_error}); falling back to rules")
        return PlanDecision(raw=str(raw or ""), error=parse_error)

    tasks, rejected = validate_plan(items, user_message)
    if not tasks:
        _logger.info(f"LLM plan produced no valid task (rejected={len(rejected)}); falling back to rules")
        return PlanDecision(raw=str(raw or ""), rejected=rejected, error="no_valid_task")

    return PlanDecision(tasks=tasks, rejected=rejected, raw=str(raw or ""))
