#!/usr/bin/env python3
"""Tests for task planning normalization."""

import unittest

from python_langgraph.task.task_planner import TaskPlanner


class TaskPlannerTest(unittest.TestCase):
    def test_build_tasks_normalizes_names_and_dependencies_before_dag(self):
        planner = TaskPlanner()

        tasks = planner._build_tasks_from_rules(
            [
                {"name": "生成世界观", "agent": "writer", "dependencies": []},
                {"name": "写章节", "agent": "writer", "dependencies": ["生成世界观"]},
            ],
            user_input="先生成世界观再写章节",
            context={},
        )

        self.assertEqual([t.name for t in tasks], ["generate_worldview", "write_chapter"])
        self.assertEqual(tasks[1].dependencies, [tasks[0].id])

    def test_plan_accepts_chinese_intent_alias(self):
        planner = TaskPlanner()

        plan = planner.plan("写章节", "继续写下一章", {})

        self.assertEqual(plan.intent, "write_chapter")
        self.assertEqual(plan.tasks[0].name, "write_chapter")
        self.assertEqual(plan.tasks[1].dependencies, [plan.tasks[0].id])
        self.assertEqual(plan.tasks[2].dependencies, [plan.tasks[0].id])

    def test_plan_multi_normalizes_intents_and_chains_them(self):
        planner = TaskPlanner()

        plan = planner.plan_multi(["生成角色", "写章节"], "先角色后章节", {})

        names = [task.name for task in plan.tasks]
        self.assertIn("generate_roles", names)
        self.assertIn("write_chapter", names)
        write_task = next(task for task in plan.tasks if task.name == "write_chapter")
        self.assertTrue(write_task.dependencies)

    def test_capability_registry_register_handler(self):
        from python_langgraph.capability_registry import CapabilityRegistry

        async def handler(user_input="", context=None, previous_results=None):
            return {"success": True}

        registry = CapabilityRegistry()
        cap = registry.register_handler("custom_task", handler, task_names=["自定义任务"])

        self.assertEqual(cap.name, "custom_task")
        self.assertTrue(registry.has("自定义任务"))
        self.assertIs(registry.get_handler("自定义任务"), handler)


if __name__ == "__main__":
    unittest.main()
