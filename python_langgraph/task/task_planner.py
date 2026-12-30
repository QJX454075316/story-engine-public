"""
Task Planner - 任务规划器
将用户意图拆解为可执行的任务列表
"""

import uuid
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("task.task_planner")



class TaskType(Enum):
    """任务类型"""
    # 数据生成类
    GENERATE_ROLES = "generate_roles"
    GENERATE_WORLDVIEW = "generate_worldview"
    GENERATE_TIMEVIEW = "generate_timeview"
    GENERATE_TIMELINE = "generate_timeline"
    GENERATE_OUTLINE = "generate_outline"
    SPLIT_OUTLINE = "split_outline"
    GENERATE_PLOT = "generate_plot"

    # 写作类
    WRITE_CHAPTER = "write_chapter"
    WRITE_SCENE = "write_scene"
    REWRITE_TEXT = "rewrite_text"
    SUMMARIZE_CHAPTER = "summarize_chapter"

    # 检查类
    CHECK_CONSISTENCY = "check_consistency"
    VALIDATE_TIMELINE = "validate_timeline"

    # 更新类
    UPDATE_MEMORY = "update_memory"
    UPDATE_STATE = "update_state"

    # 决策类
    DECIDE_PLOT = "decide_plot"
    DECIDE_CHARACTER = "decide_character"
    CHECK_WORLD_CONSTRAINTS = "check_world_constraints"


class TaskStatus(Enum):
    """任务状态"""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class Task:
    """任务定义"""
    id: str
    name: str
    task_type: str
    agent: str                              # 负责执行的 Agent
    params: Dict[str, Any] = field(default_factory=dict)
    dependencies: List[str] = field(default_factory=list)  # 依赖的任务 ID
    status: str = TaskStatus.PENDING.value
    result: Optional[Dict[str, Any]] = None
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "task_type": self.task_type,
            "agent": self.agent,
            "params": self.params,
            "dependencies": self.dependencies,
            "status": self.status,
            "result": self.result,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Task":
        return cls(
            id=data.get("id", ""),
            name=data.get("name", ""),
            task_type=data.get("task_type", ""),
            agent=data.get("agent", ""),
            params=data.get("params", {}),
            dependencies=data.get("dependencies", []),
            status=data.get("status", TaskStatus.PENDING.value),
            result=data.get("result"),
            error=data.get("error", ""),
        )


@dataclass
class TaskPlan:
    """任务计划"""
    id: str
    intent: str
    tasks: List[Task] = field(default_factory=list)
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "intent": self.intent,
            "tasks": [t.to_dict() for t in self.tasks],
            "created_at": self.created_at,
        }


class TaskPlanner:
    """
    任务规划器

    职责：
    1. 将用户意图拆解为任务列表
    2. 确定任务执行顺序
    3. 管理任务依赖关系
    """

    # 意图到任务的映射规则
    INTENT_TASK_RULES = {
        "write_chapter": [
            # 简化流程：直接写章节（复杂流程需要更多上下文数据）
            {"name": "write_chapter", "agent": "writer", "dependencies": []},
            # 后处理
            {"name": "check_consistency", "agent": "consistency", "dependencies": ["write_chapter"]},
            {"name": "update_memory", "agent": "memory", "dependencies": ["write_chapter"]},
        ],
        "generate_roles": [
            {"name": "generate_roles", "agent": "writer", "dependencies": []},
            {"name": "update_memory", "agent": "memory", "dependencies": ["generate_roles"]},
        ],
        "modify_roles": [
            {"name": "modify_roles", "agent": "writer", "dependencies": []},
            {"name": "update_memory", "agent": "memory", "dependencies": ["modify_roles"]},
        ],
        "generate_worldview": [
            {"name": "generate_worldview", "agent": "writer", "dependencies": []},
            {"name": "update_memory", "agent": "memory", "dependencies": ["generate_worldview"]},
        ],
        "update_canon": [
            {"name": "update_canon", "agent": "writer", "dependencies": []},
            {"name": "update_memory", "agent": "memory", "dependencies": ["update_canon"]},
        ],
        "generate_timeline": [
            {"name": "generate_timeline", "agent": "writer", "dependencies": []},
            {"name": "validate_timeline", "agent": "timeline", "dependencies": ["generate_timeline"]},
            {"name": "update_memory", "agent": "memory", "dependencies": ["validate_timeline"]},
        ],
        "generate_outline": [
            {"name": "generate_outline", "agent": "writer", "dependencies": []},
            {"name": "update_memory", "agent": "memory", "dependencies": ["generate_outline"]},
        ],
        "split_outline": [
            {"name": "split_outline", "agent": "writer", "dependencies": []},
        ],
        "generate_plot": [
            {"name": "generate_plot", "agent": "plot", "dependencies": []},
            {"name": "check_world_constraints", "agent": "world", "dependencies": ["generate_plot"]},
        ],
        "rewrite_text": [
            {"name": "rewrite_text", "agent": "writer", "dependencies": []},
            {"name": "check_consistency", "agent": "consistency", "dependencies": ["rewrite_text"]},
        ],
        "summarize_chapter": [
            {"name": "summarize_chapter", "agent": "writer", "dependencies": []},
            {"name": "update_memory", "agent": "memory", "dependencies": ["summarize_chapter"]},
        ],
        "check_consistency": [
            {"name": "check_consistency", "agent": "consistency", "dependencies": []},
        ],
        "expand_content": [
            {"name": "expand_content", "agent": "writer", "dependencies": []},
        ],
        "generate_dialogue": [
            {"name": "generate_dialogue", "agent": "writer", "dependencies": []},
        ],
        "generate_title": [
            {"name": "generate_title", "agent": "writer", "dependencies": []},
        ],
        "analyze_chapter": [
            {"name": "analyze_chapter", "agent": "writer", "dependencies": []},
        ],
    }

    def __init__(self, model_config: Optional[Dict[str, Any]] = None):
        self._task_counter = 0
        self.model_config = model_config or {}

    def plan_with_llm(
        self,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> TaskPlan:
        """
        使用 LLM 智能规划任务

        让 LLM 分析用户需求，决定需要执行哪些任务及其顺序

        Args:
            user_input: 用户输入
            context: 额外上下文（作品信息等）

        Returns:
            TaskPlan 任务计划
        """
        from datetime import datetime
        from ..core.llm import complete

        plan_id = self._generate_plan_id()
        context = context or {}

        # 构建规划提示
        planning_prompt = f"""你是一个小说创作任务规划专家。请分析用户需求，拆解为具体的执行任务。

用户需求：{user_input}

当前作品信息：
- 标题：{context.get('novel_title', '未命名')}
- 类型：{context.get('novel_genre', '其他')}
- 已有角色：{str(context.get('roles', '无'))[:200]}
- 已有世界观：{str(context.get('worldview', '无'))[:200]}
- 已有大纲：{str(context.get('outline', '无'))[:200]}

可选任务类型（必须使用以下英文名称，不要使用中文）：
- generate_worldview: 生成世界观
- generate_roles: 生成角色
- generate_timeline: 生成时间线
- generate_outline: 生成故事大纲
- split_outline: 拆分大纲为章节
- generate_plot: 生成剧情单元
- write_chapter: 写章节正文
- check_consistency: 检查一致性

请返回 JSON 格式的任务列表：

```json
[
  {{
    "name": "generate_worldview",
    "agent": "writer",
    "order": 1,
    "dependencies": []
  }}
]
```

重要规则：
1. name 字段必须使用上述英文任务名，不要使用中文！
2. 任务应该有明确的执行顺序
3. 只返回必要的任务，不要过度拆分
4. 必须返回 JSON 数组格式"""

        # 调用 LLM
        try:
            profile = self.model_config.get("stage_model_profile") or self.model_config.get("model_profile") or {}
            planning_config = profile.get("planning", {}) if isinstance(profile, dict) else {}
            response = complete(
                system="你是一个任务规划专家，只返回 JSON 格式的结果。",
                user=planning_prompt,
                provider=self.model_config.get("provider", "openai_compatible"),
                api_key=self.model_config.get("api_key", ""),
                base_url=self.model_config.get("base_url", ""),
                model=self.model_config.get("model", "gpt-4o-mini"),
                chat_path=self.model_config.get("chat_path", ""),
                anthropic_version=self.model_config.get("anthropic_version", "2023-06-01"),
                temperature=planning_config.get("temperature", 0.3),  # 低温度保证稳定输出
                proxy=self.model_config.get("proxy", ""),
            )

            # 解析 LLM 返回的任务列表
            task_rules = self._parse_llm_tasks(response)
            _logger.info(f"LLM planned {len(task_rules)} tasks")

        except Exception as e:
            _logger.error(f"LLM planning failed: {e}, using default")
            # LLM 失败时使用默认规则
            task_rules = self._get_default_rules_for_input(user_input)

        tasks = self._build_tasks_from_rules(task_rules, user_input, context)

        return TaskPlan(
            id=plan_id,
            intent="llm_planned",
            tasks=tasks,
            created_at=datetime.now().isoformat(),
        )

    def _parse_llm_tasks(self, response: str) -> List[Dict[str, Any]]:
        """解析 LLM 返回的任务列表"""
        from ..core.json_utils import extract_json

        result = extract_json(response)
        if result and isinstance(result, list):
            result.sort(key=lambda t: t.get("order", 0))
            return result
        return []

    def _get_default_rules_for_input(self, user_input: str) -> List[Dict[str, Any]]:
        """根据用户输入推断默认任务"""
        # 简单的关键词匹配
        if "隐藏世界观" in user_input or "隐藏设定" in user_input or "真相" in user_input or "Canon" in user_input:
            return [{"name": "update_canon", "agent": "writer", "dependencies": []}]
        if "世界观" in user_input or "阵营" in user_input or "设定" in user_input:
            return [{"name": "generate_worldview", "agent": "writer", "dependencies": []}]
        if "角色" in user_input or "人物" in user_input:
            return [{"name": "generate_roles", "agent": "writer", "dependencies": []}]
        if "大纲" in user_input:
            return [{"name": "generate_outline", "agent": "writer", "dependencies": []}]
        # 默认生成世界观
        return [{"name": "generate_worldview", "agent": "writer", "dependencies": []}]

    def plan(
        self,
        intent: str,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        goal: Optional[Any] = None,  # GoalResult from goal_analyzer
    ) -> TaskPlan:
        """
        根据意图生成任务计划

        Args:
            intent: 用户意图
            user_input: 用户输入
            context: 额外上下文
            goal: GoalAnalyzer 的分析结果，用于 volume-aware 规划

        Returns:
            TaskPlan 任务计划
        """
        if goal is not None and hasattr(goal, 'goal_type'):
            return self.plan_from_goal(goal, intent, user_input, context)
        return self._plan_from_intent(intent, user_input, context)

    def _plan_from_intent(self, intent: str, user_input: str, context: Optional[Dict[str, Any]] = None) -> TaskPlan:
        """内部：根据意图生成任务计划"""
        from datetime import datetime
        from ..capability_registry import normalize_task_name

        plan_id = self._generate_plan_id()
        context = context or {}
        intent = normalize_task_name(intent)

        # 获取任务规则
        task_rules = self.INTENT_TASK_RULES.get(intent, self._get_default_rules(intent))
        tasks = self._build_tasks_from_rules(task_rules, user_input, context)

        return TaskPlan(
            id=plan_id,
            intent=intent,
            tasks=tasks,
            created_at=datetime.now().isoformat(),
        )

    def plan_multi(
        self,
        intents: List[str],
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        goals: Optional[List[Any]] = None,  # List[GoalResult]
    ) -> TaskPlan:
        """
        根据多个意图生成合并的任务计划

        按照 intents 顺序串联任务，前一意图的最后一个任务作为后一意图第一个任务的依赖。

        Args:
            intents: 意图类型列表（按执行顺序）
            user_input: 用户输入
            context: 额外上下文
            goals: GoalAnalyzer 分析结果列表，一一对应 intents

        Returns:
            TaskPlan 合并后的任务计划
        """
        from datetime import datetime

        plan_id = self._generate_plan_id()
        context = context or {}

        all_tasks = []
        task_id_map = {}  # name -> id 映射（仅当前意图内部）
        previous_last_task_id = None

        for intent in intents:
            from ..capability_registry import normalize_task_name
            intent = normalize_task_name(intent)
            task_rules = self.INTENT_TASK_RULES.get(intent, self._get_default_rules(intent))
            task_rules = self._normalize_task_rules(task_rules)
            intent_task_id_map = {}  # 当前意图内部的 name -> id

            for rule in task_rules:
                task_id = self._generate_task_id()
                intent_task_id_map[rule["name"]] = task_id

                # 解析内部依赖
                dependencies = []
                for dep_name in rule.get("dependencies", []):
                    if dep_name in intent_task_id_map:
                        dependencies.append(intent_task_id_map[dep_name])

                # 跨意图依赖：当前意图第一个无内部依赖的任务依赖上一意图的最后一个任务
                if len(dependencies) == 0 and previous_last_task_id:
                    dependencies.append(previous_last_task_id)

                task = Task(
                    id=task_id,
                    name=rule["name"],
                    task_type=rule["name"],
                    agent=rule["agent"],
                    params={
                        "user_input": user_input,
                        "context": context,
                    },
                    dependencies=dependencies,
                )
                all_tasks.append(task)

            # 记录此意图的最后一个任务 ID
            if all_tasks:
                previous_last_task_id = all_tasks[-1].id

        return TaskPlan(
            id=plan_id,
            intent=",".join(intents),
            tasks=all_tasks,
            created_at=datetime.now().isoformat(),
        )

    def plan_from_goal(
        self,
        goal: Any,  # GoalResult
        intent: str,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> TaskPlan:
        """
        根据 GoalAnalyzer 的分析结果进行 volume-aware 任务规划。

        根据目标类型和预估篇幅，自动调整任务链和参数。
        """
        from datetime import datetime
        from ..capability_registry import normalize_task_name

        plan_id = self._generate_plan_id()
        context = context or {}
        intent = normalize_task_name(intent)
        goal_type = getattr(goal, 'goal_type', 'write_chapters')

        # 根据目标类型选择任务链
        if goal_type == 'create_world':
            task_rules = self._expand_for_create_world(context)
        elif goal_type == 'write_chapters':
            task_rules = self._expand_for_volume(goal, context)
        elif goal_type == 'revise_content':
            task_rules = self._expand_for_revise(intent, user_input, context)
        elif goal_type == 'query_info':
            task_rules = self.INTENT_TASK_RULES.get(intent) or self._get_default_rules(intent)
        elif goal_type == 'mixed':
            task_rules = self._expand_for_mixed(goal, intent, user_input, context)
        else:
            task_rules = self.INTENT_TASK_RULES.get(intent) or self._get_default_rules(intent)

        # 注入 volume 参数到任务
        estimated_chapters = getattr(goal, 'estimated_chapters', 0) or 0
        estimated_words = getattr(goal, 'estimated_words', 0) or 0

        extra_params = {}
        if estimated_chapters:
            extra_params["estimated_chapters"] = estimated_chapters
        if estimated_words:
            extra_params["estimated_words"] = estimated_words
        tasks = self._build_tasks_from_rules(task_rules, user_input, context, extra_params)

        return TaskPlan(
            id=plan_id,
            intent=intent,
            tasks=tasks,
            created_at=datetime.now().isoformat(),
        )

    def _expand_for_create_world(self, context: Dict) -> List[Dict[str, Any]]:
        """为 create_world 目标构建完整的世界构建任务链。"""
        tasks = []
        has_roles = bool(context.get("roles") or context.get("characters"))
        has_worldview = bool(context.get("worldview") or context.get("worldviewData"))
        has_outline = bool(context.get("outline") or context.get("outlineData"))
        has_timeline = bool(context.get("timeline") or context.get("timelineData"))

        if not has_worldview:
            tasks.append({"name": "generate_worldview", "agent": "writer", "dependencies": []})
        if not has_roles:
            deps = [tasks[-1]["name"]] if tasks else []
            tasks.append({"name": "generate_roles", "agent": "writer", "dependencies": deps})
        if not has_outline:
            deps = [tasks[-1]["name"]] if tasks else []
            tasks.append({"name": "generate_outline", "agent": "writer", "dependencies": deps})
        if not has_timeline:
            deps = [tasks[-1]["name"]] if tasks else []
            tasks.append({"name": "generate_timeline", "agent": "writer", "dependencies": deps})
        return tasks or [{"name": "generate_worldview", "agent": "writer", "dependencies": []}]

    def _expand_for_volume(self, goal: Any, context: Dict) -> List[Dict[str, Any]]:
        """根据预估篇幅扩展章节写作任务链。"""
        estimated_chapters = getattr(goal, 'estimated_chapters', 0) or 0
        if estimated_chapters <= 1:
            return self.INTENT_TASK_RULES.get("write_chapter", [
                {"name": "write_chapter", "agent": "writer", "dependencies": []},
            ])
        # 多章写作：插入剧情规划 + 批量控制
        tasks = self.INTENT_TASK_RULES.get("write_chapter", [
            {"name": "write_chapter", "agent": "writer", "dependencies": []},
        ])
        return tasks

    def _expand_for_revise(self, intent: str, user_input: str, context: Dict) -> List[Dict[str, Any]]:
        """为 revise_content 目标构建改写任务链（含一致性检查）。"""
        tasks = []
        if "改写" in user_input or "重写" in user_input or "rewrite" in intent:
            tasks.append({"name": "rewrite_text", "agent": "writer", "dependencies": []})
            tasks.append({"name": "check_consistency", "agent": "consistency",
                          "dependencies": [tasks[-1]["name"]]})
        else:
            tasks = self.INTENT_TASK_RULES.get(intent) or self._get_default_rules(intent)
        return tasks

    def _expand_for_mixed(self, goal: Any, intent: str, user_input: str, context: Dict) -> List[Dict[str, Any]]:
        """为 mixed 目标组合多个子任务链。"""
        subtasks = getattr(goal, 'subtasks', []) or []
        if not subtasks:
            return self.INTENT_TASK_RULES.get(intent) or self._get_default_rules(intent)
        all_rules = []
        for st in subtasks:
            for intent_key, rules in self.INTENT_TASK_RULES.items():
                if st in intent_key or intent_key in st:
                    all_rules.extend(rules)
                    break
        return all_rules or self.INTENT_TASK_RULES.get(intent) or self._get_default_rules(intent)

    # v6.5: Explicit prerequisite checks
    PREREQUISITE_CHECKS: Dict[str, List[str]] = {
        "write_chapter": ["outline", "timeline", "characters", "worldview"],
        "generate_outline": ["characters", "worldview"],
        "generate_roles": ["worldview"],
        "generate_timeline": ["outline"],
        "split_outline": ["outline"],
    }

    def check_prerequisites(
        self, intent: str, context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        v6.5: Explicit prerequisite checking.
        write_chapter → verify outline_exists, character_exists, world_exists.
        Returns missing list and prerequisite tasks to insert.
        """
        checks = self.PREREQUISITE_CHECKS.get(intent, [])
        if not checks:
            return {"satisfied": True, "missing": [], "prerequisite_tasks": []}

        state_map = {
            "worldview": bool(context.get("worldview") or context.get("worldviewData")),
            "characters": bool(context.get("roles") or context.get("characters")),
            "outline": bool(context.get("outline") or context.get("outlineData")),
            "timeline": bool(context.get("timeline") or context.get("timelineData")),
        }
        missing = [k for k in checks if not state_map.get(k)]
        prerequisite_tasks = [f"generate_{m}" for m in missing]
        return {
            "satisfied": len(missing) == 0,
            "missing": missing,
            "prerequisite_tasks": prerequisite_tasks,
        }

    def _get_default_rules(self, intent: str) -> List[Dict[str, Any]]:
        """获取默认任务规则"""
        return [
            {"name": intent, "agent": "writer", "dependencies": []},
        ]

    def _build_tasks_from_rules(
        self,
        task_rules: List[Dict[str, Any]],
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> List[Task]:
        """Normalize task rules before converting them into executable Tasks."""
        context = context or {}
        normalized_rules = self._normalize_task_rules(task_rules)
        tasks: List[Task] = []
        task_id_map: Dict[str, str] = {}

        for rule in normalized_rules:
            task_id = self._generate_task_id()
            task_id_map[rule["name"]] = task_id

            dependencies = []
            for dep_name in rule.get("dependencies", []):
                if dep_name in task_id_map:
                    dependencies.append(task_id_map[dep_name])

            params = {
                "user_input": user_input,
                "context": context,
            }
            if extra_params:
                params.update(extra_params)

            task = Task(
                id=task_id,
                name=rule["name"],
                task_type=rule["name"],
                agent=rule.get("agent") or self._infer_agent(rule["name"]),
                params=params,
                dependencies=dependencies,
            )
            tasks.append(task)

        return tasks

    def _normalize_task_rules(self, task_rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Normalize task names and dependency names before DAG construction."""
        from ..capability_registry import normalize_task_name

        normalized = []
        for rule in task_rules or []:
            raw_name = str(rule.get("name", "")).strip()
            if not raw_name:
                continue
            name = normalize_task_name(raw_name)
            deps = [
                normalize_task_name(str(dep).strip())
                for dep in rule.get("dependencies", [])
                if str(dep).strip()
            ]
            normalized_rule = dict(rule)
            normalized_rule["name"] = name
            normalized_rule["dependencies"] = deps
            normalized_rule["agent"] = normalized_rule.get("agent") or self._infer_agent(name)
            normalized.append(normalized_rule)
        return normalized

    def _infer_agent(self, task_name: str) -> str:
        if task_name in {"check_consistency"}:
            return "consistency"
        if task_name in {"validate_timeline"}:
            return "timeline"
        if task_name in {"generate_plot", "decide_plot"}:
            return "plot"
        if task_name in {"check_world_constraints"}:
            return "world"
        if task_name in {"update_memory", "update_state"}:
            return "memory"
        return "writer"

    def _generate_plan_id(self) -> str:
        """生成计划 ID"""
        return f"plan_{uuid.uuid4().hex[:8]}"

    def _generate_task_id(self) -> str:
        """生成任务 ID"""
        self._task_counter += 1
        return f"task_{self._task_counter}_{uuid.uuid4().hex[:6]}"

    def get_ready_tasks(self, plan: TaskPlan) -> List[Task]:
        """
        获取可以执行的任务（依赖已满足）

        Args:
            plan: 任务计划

        Returns:
            可执行的任务列表
        """
        ready_tasks = []
        completed_ids = set()

        # 收集已完成的任务
        for task in plan.tasks:
            if task.status == TaskStatus.COMPLETED.value:
                completed_ids.add(task.id)

        # 检查每个待执行任务
        for task in plan.tasks:
            if task.status != TaskStatus.PENDING.value:
                continue

            # 检查依赖是否全部满足
            all_deps_satisfied = all(
                dep_id in completed_ids
                for dep_id in task.dependencies
            )

            if all_deps_satisfied:
                ready_tasks.append(task)

        return ready_tasks

    def mark_task_completed(self, plan: TaskPlan, task_id: str, result: Dict[str, Any]) -> None:
        """标记任务完成"""
        for task in plan.tasks:
            if task.id == task_id:
                task.status = TaskStatus.COMPLETED.value
                task.result = result
                break

    def mark_task_failed(self, plan: TaskPlan, task_id: str, error: str) -> None:
        """标记任务失败"""
        for task in plan.tasks:
            if task.id == task_id:
                task.status = TaskStatus.FAILED.value
                task.error = error
                break

    def is_plan_completed(self, plan: TaskPlan) -> bool:
        """检查计划是否完成"""
        for task in plan.tasks:
            if task.status in [TaskStatus.PENDING.value, TaskStatus.RUNNING.value]:
                return False
        return True

    def get_plan_progress(self, plan: TaskPlan) -> Dict[str, Any]:
        """获取计划进度"""
        total = len(plan.tasks)
        completed = sum(1 for t in plan.tasks if t.status == TaskStatus.COMPLETED.value)
        failed = sum(1 for t in plan.tasks if t.status == TaskStatus.FAILED.value)
        pending = sum(1 for t in plan.tasks if t.status == TaskStatus.PENDING.value)
        running = sum(1 for t in plan.tasks if t.status == TaskStatus.RUNNING.value)

        return {
            "total": total,
            "completed": completed,
            "failed": failed,
            "pending": pending,
            "running": running,
            "progress": completed / total if total > 0 else 0,

        }
