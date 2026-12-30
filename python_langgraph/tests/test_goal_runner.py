#!/usr/bin/env python3
"""Tests for the Python CLI goal/state driven runner."""

import unittest
import json
import tempfile
from pathlib import Path

from python_langgraph.intent.intent_decision import decide_intent


class GoalRunnerTest(unittest.IsolatedAsyncioTestCase):
    def test_goal_planner_expands_write_chapter_prerequisites(self):
        from python_langgraph.intent.goal_runner import GoalPlanner

        planner = GoalPlanner()
        plan = planner.build_plan(
            "写第一章",
            {"intent": "write_chapter", "intents": ["write_chapter"]},
            {
                "novel_title": "源",
                "novel_genre": "科幻",
                "chapters": [],
            },
        )

        self.assertEqual(
            [step.intent for step in plan.steps],
            [
                "generate_worldview",
                "generate_roles",
                "generate_outline",
                "generate_timeline",
                "write_chapter",
            ],
        )
        self.assertEqual(plan.primary_goal, "write_chapter")
        self.assertIn("has_timeline", plan.missing_prerequisites)

    def test_goal_planner_preserves_multi_step_order_and_inserts_missing_plan_assets(self):
        from python_langgraph.intent.goal_runner import GoalPlanner

        decision = decide_intent("先补充隐藏世界观，然后生成公开世界观和主要角色，再写第一章")
        plan = GoalPlanner().build_plan(
            "先补充隐藏世界观，然后生成公开世界观和主要角色，再写第一章",
            {
                "intent": decision.primary_intent,
                "intents": decision.all_intents,
                "decision": decision.to_dict(),
            },
            {
                "novel_title": "源",
                "novel_genre": "科幻",
                "chapters": [],
            },
        )

        self.assertEqual(
            [step.intent for step in plan.steps],
            [
                "update_canon",
                "generate_worldview",
                "generate_roles",
                "generate_outline",
                "generate_timeline",
                "write_chapter",
            ],
        )
        self.assertEqual(plan.steps[-1].depends_on, ["generate_timeline"])

    async def test_goal_runner_executes_goal_steps_with_override_intent(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.orchestrator_result import OrchestratorResult

        class FakeOrchestrator:
            def __init__(self):
                self.model_config = {}
                self.calls = []

            async def process_user_input(self, user_input, context=None, override_intent=None):
                self.calls.append((override_intent, user_input))
                context[override_intent] = True
                return OrchestratorResult(
                    success=True,
                    intent=override_intent,
                    output={
                        "raw_response": f"done:{override_intent}",
                        "sections": {override_intent: f"section:{override_intent}"},
                    },
                    metadata={"tasks_completed": 1, "tasks_total": 1},
                )

        orch = FakeOrchestrator()
        result = await GoalRunner(orch).run(
            "写第一章",
            {
                "runtime_entrypoint": "python_cli",
                "novel_title": "源",
                "novel_genre": "科幻",
                "chapters": [],
            },
        )

        self.assertTrue(result.success)
        self.assertEqual([call[0] for call in orch.calls], [
            "generate_worldview",
            "generate_roles",
            "generate_outline",
            "generate_timeline",
            "write_chapter",
        ])
        self.assertEqual(result.output["raw_response"], "done:write_chapter")
        self.assertEqual(result.metadata["goal_steps_completed"], 5)
        self.assertEqual(result.metadata["goal_plan"]["steps"][-1]["intent"], "write_chapter")

    async def test_goal_runner_emits_ui_progress_events_for_each_step(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.orchestrator_result import OrchestratorResult

        class FakeOrchestrator:
            def __init__(self):
                self.model_config = {}

            async def process_user_input(self, user_input, context=None, override_intent=None):
                context[override_intent] = True
                return OrchestratorResult(
                    success=True,
                    intent=override_intent,
                    output={"raw_response": f"done:{override_intent}"},
                    metadata={},
                )

        events = []

        async def progress_callback(event):
            events.append(event)

        result = await GoalRunner(FakeOrchestrator()).run(
            "写第一章",
            {
                "runtime_entrypoint": "python_cli",
                "novel_title": "源",
                "novel_genre": "科幻",
                "chapters": [],
            },
            progress_callback=progress_callback,
        )

        self.assertTrue(result.success)
        event_types = [event["type"] for event in events]
        self.assertIn("task_start", event_types)
        self.assertIn("task_complete", event_types)
        self.assertIn("progress", event_types)
        first_task = next(event for event in events if event["type"] == "task_start")["task"]
        self.assertEqual(first_task["intent"], "generate_worldview")
        final_progress = [event for event in events if event["type"] == "progress"][-1]
        self.assertEqual(final_progress["completed"], 5)
        self.assertEqual(final_progress["total"], 5)

    async def test_goal_runner_refreshes_workspace_state_between_steps(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.orchestrator_result import OrchestratorResult

        with tempfile.TemporaryDirectory() as tmp:
            work_path = Path(tmp)
            self._write_empty_work(work_path)

            class FakeOrchestrator:
                def __init__(self, root):
                    self.model_config = {}
                    self.root = root
                    self.calls = []
                    self.roles_saw_worldview = ""

                async def process_user_input(self, user_input, context=None, override_intent=None):
                    self.calls.append(override_intent)
                    if override_intent == "generate_worldview":
                        (self.root / "worldviews.json").write_text(
                            json.dumps({"wv": {"rules": ["源场存在"]}}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_roles":
                        self.roles_saw_worldview = context.get("worldview", "")
                        (self.root / "characters.json").write_text(
                            json.dumps({"hero": {"name": "林川"}}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_outline":
                        (self.root / "outline.json").write_text(
                            json.dumps({"items": [{"order": 1, "title": "第一章"}]}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_timeline":
                        (self.root / "timelines.json").write_text(
                            json.dumps({"plot_timeline": [{"chapter": 1, "event": "异常出现"}]}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    return OrchestratorResult(
                        success=True,
                        intent=override_intent,
                        output={"raw_response": f"done:{override_intent}"},
                        metadata={},
                    )

            orch = FakeOrchestrator(work_path)
            result = await GoalRunner(orch).run(
                "写第一章",
                {
                    "runtime_entrypoint": "python_cli",
                    "work_path": str(work_path),
                    "novel_title": "源",
                    "novel_genre": "科幻",
                    "roles": "{}",
                    "worldview": "{}",
                    "timeline": "{}",
                    "outline": '{"items":[]}',
                    "chapters": [],
                },
            )

            self.assertTrue(result.success)
            self.assertEqual(orch.calls[-1], "write_chapter")
            self.assertIn("源场存在", orch.roles_saw_worldview)

    def test_goal_runner_write_step_fills_missing_chapter_gap(self):
        from python_langgraph.agent_os.goal_runner import GoalPlan, GoalRunner, GoalStep
        from python_langgraph.agent_os.models import GoalRequest

        runner = GoalRunner(type("FakeOrch", (), {"model_config": {}})())
        context = {
            "chapters": [
                {"order": 1},
                {"order": 2},
                {"order": 3},
                {"order": 4},
                {"order": 6},
            ],
        }

        runner._prepare_step_context(
            GoalStep(intent="write_chapter"),
            context,
            "继续写下一章",
            GoalRequest(raw_text="继续写下一章", goal_type="write"),
            GoalPlan(primary_goal="write_chapter", steps=[GoalStep(intent="write_chapter")]),
        )

        self.assertEqual(context["chapter_id"], 5)
        self.assertEqual(context["next_chapter_id"], 5)

    def test_goal_runner_write_step_uses_explicit_chapter_before_stale_context(self):
        from python_langgraph.agent_os.goal_runner import GoalPlan, GoalRunner, GoalStep
        from python_langgraph.agent_os.models import GoalRequest

        runner = GoalRunner(type("FakeOrch", (), {"model_config": {}})())
        step = GoalStep(intent="write_chapter", description="写第5章（共需5章）")
        context = {
            "chapter_id": 6,
            "chapter_index": 6,
            "next_chapter_id": 6,
            "chapters": [{"order": 1}, {"order": 2}, {"order": 3}, {"order": 4}],
        }

        runner._prepare_step_context(
            step,
            context,
            "生成第1到第5章",
            GoalRequest(raw_text="生成第1到第5章", goal_type="write"),
            GoalPlan(primary_goal="write_chapter", steps=[step]),
        )

        self.assertEqual(context["chapter_id"], 5)
        self.assertEqual(context["chapter_index"], 5)

    async def test_goal_runner_persists_section_output_when_orchestrator_only_returns_sections(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.orchestrator_result import OrchestratorResult

        with tempfile.TemporaryDirectory() as tmp:
            work_path = Path(tmp)
            self._write_empty_work(work_path)
            (work_path / "worldviews.json").write_text(
                json.dumps({"wv": {"rules": ["源场存在"]}}, ensure_ascii=False),
                encoding="utf-8",
            )
            (work_path / "characters.json").write_text(
                json.dumps({"hero": {"name": "林川"}}, ensure_ascii=False),
                encoding="utf-8",
            )
            (work_path / "outline.json").write_text(
                json.dumps({
                    "items": [
                        {"title": f"第{i}章 旧大纲", "summary": "旧"}
                        for i in range(1, 6)
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            new_outline = json.dumps([
                {"title": f"第{i}章 新大纲", "summary": "新", "volume": "第一卷"}
                for i in range(1, 13)
            ], ensure_ascii=False)

            class FakeOrchestrator:
                def __init__(self):
                    self.model_config = {}
                    self.calls = []

                async def process_user_input(self, user_input, context=None, override_intent=None):
                    self.calls.append(override_intent)
                    return OrchestratorResult(
                        success=True,
                        intent=override_intent,
                        output={
                            "raw_response": new_outline,
                            "sections": {"outline": new_outline},
                        },
                        metadata={},
                    )

            result = await GoalRunner(FakeOrchestrator()).run(
                "先生成第一卷故事的完整大纲",
                {
                    "runtime_entrypoint": "python_cli",
                    "work_path": str(work_path),
                    "novel_title": "源",
                    "novel_genre": "科幻",
                },
            )

            self.assertTrue(result.success)
            persisted = json.loads((work_path / "outline.json").read_text(encoding="utf-8"))
            self.assertEqual(len(persisted["items"]), 12)
            self.assertEqual(persisted["items"][0]["title"], "第1章 新大纲")
            self.assertIn("outline", result.metadata["updated_sections"])

    async def test_goal_runner_merges_missing_outline_batch_without_dropping_existing_items(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.orchestrator_result import OrchestratorResult

        with tempfile.TemporaryDirectory() as tmp:
            work_path = Path(tmp)
            self._write_empty_work(work_path)
            (work_path / "worldviews.json").write_text(
                json.dumps({"wv": {"rules": ["源场存在"]}}, ensure_ascii=False),
                encoding="utf-8",
            )
            (work_path / "characters.json").write_text(
                json.dumps({"hero": {"name": "林川"}}, ensure_ascii=False),
                encoding="utf-8",
            )
            existing_items = [
                {"order": i, "title": f"第{i}章 旧大纲", "summary": "旧"}
                for i in [*range(1, 11), *range(16, 21)]
            ]
            (work_path / "outline.json").write_text(
                json.dumps({
                    "total_chapters": 20,
                    "items": existing_items,
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            missing_outline = json.dumps([
                {"order": i, "title": f"第{i}章 补充大纲", "summary": "补充"}
                for i in range(11, 16)
            ], ensure_ascii=False)

            class FakeOrchestrator:
                def __init__(self):
                    self.model_config = {}
                    self.calls = []

                async def process_user_input(self, user_input, context=None, override_intent=None):
                    self.calls.append(override_intent)
                    return OrchestratorResult(
                        success=True,
                        intent=override_intent,
                        output={
                            "raw_response": missing_outline,
                            "sections": {"outline": missing_outline},
                        },
                        metadata={},
                    )

            result = await GoalRunner(FakeOrchestrator()).run(
                "补充缺失的第11章到第15章大纲",
                {
                    "runtime_entrypoint": "python_cli",
                    "work_path": str(work_path),
                    "novel_title": "源",
                    "novel_genre": "科幻",
                },
            )

            self.assertTrue(result.success)
            persisted = json.loads((work_path / "outline.json").read_text(encoding="utf-8"))
            self.assertEqual([item["order"] for item in persisted["items"]], list(range(1, 21)))
            self.assertEqual(persisted["items"][10]["title"], "第11章 补充大纲")
            self.assertEqual(persisted["items"][15]["title"], "第16章 旧大纲")

    async def test_goal_runner_stops_when_prerequisite_does_not_update_state(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.intent.goal_runner import load_goal_checkpoint
        from python_langgraph.orchestrator_result import OrchestratorResult

        with tempfile.TemporaryDirectory() as tmp:
            work_path = Path(tmp)
            self._write_empty_work(work_path)

            class FakeOrchestrator:
                def __init__(self):
                    self.model_config = {}
                    self.calls = []

                async def process_user_input(self, user_input, context=None, override_intent=None):
                    self.calls.append(override_intent)
                    return OrchestratorResult(
                        success=True,
                        intent=override_intent,
                        output={"raw_response": "empty"},
                        metadata={},
                    )

            orch = FakeOrchestrator()
            result = await GoalRunner(orch).run(
                "写第一章",
                {
                    "runtime_entrypoint": "python_cli",
                    "work_path": str(work_path),
                    "novel_title": "源",
                    "novel_genre": "科幻",
                    "roles": "{}",
                    "worldview": "{}",
                    "timeline": "{}",
                    "outline": '{"items":[]}',
                    "chapters": [],
                },
            )

            self.assertFalse(result.success)
            self.assertEqual(orch.calls, ["generate_worldview"])
            self.assertEqual(result.metadata["goal_state_error"]["intent"], "generate_worldview")
            self.assertIn("未更新项目状态", result.error)
            checkpoint = load_goal_checkpoint(work_path)
            self.assertEqual(checkpoint["status"], "failed")
            self.assertEqual(checkpoint["failed_step"], "generate_worldview")
            self.assertEqual(checkpoint["completed_steps"], [])

    async def test_goal_runner_skips_prerequisite_step_when_state_is_already_satisfied(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.intent.goal_runner import load_goal_checkpoint
        from python_langgraph.orchestrator_result import OrchestratorResult

        with tempfile.TemporaryDirectory() as tmp:
            work_path = Path(tmp)
            self._write_empty_work(work_path)

            class FakeOrchestrator:
                def __init__(self, root):
                    self.model_config = {}
                    self.root = root
                    self.calls = []

                async def process_user_input(self, user_input, context=None, override_intent=None):
                    self.calls.append(override_intent)
                    if override_intent == "generate_worldview":
                        (self.root / "worldviews.json").write_text(
                            json.dumps({"wv": {"rules": ["源场存在"]}}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                        (self.root / "characters.json").write_text(
                            json.dumps({"hero": {"name": "林川"}}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_outline":
                        (self.root / "outline.json").write_text(
                            json.dumps({"items": [{"order": 1, "title": "第一章"}]}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_timeline":
                        (self.root / "timelines.json").write_text(
                            json.dumps({"plot_timeline": [{"chapter": 1, "event": "异常出现"}]}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    return OrchestratorResult(
                        success=True,
                        intent=override_intent,
                        output={"raw_response": f"done:{override_intent}"},
                        metadata={},
                    )

            orch = FakeOrchestrator(work_path)
            result = await GoalRunner(orch).run(
                "写第一章",
                {
                    "runtime_entrypoint": "python_cli",
                    "work_path": str(work_path),
                    "novel_title": "源",
                    "novel_genre": "科幻",
                    "roles": "{}",
                    "worldview": "{}",
                    "timeline": "{}",
                    "outline": '{"items":[]}',
                    "chapters": [],
                },
            )

            self.assertTrue(result.success)
            self.assertEqual(orch.calls, [
                "generate_worldview",
                "generate_outline",
                "generate_timeline",
                "write_chapter",
            ])
            self.assertIn("generate_roles", result.metadata["goal_skipped_steps"])
            checkpoint = load_goal_checkpoint(work_path)
            self.assertEqual(checkpoint["status"], "completed")
            self.assertEqual(checkpoint["completed_steps"], [
                "generate_worldview",
                "generate_roles",
                "generate_outline",
                "generate_timeline",
                "write_chapter",
            ])
            self.assertEqual(checkpoint["skipped_steps"], ["generate_roles"])

    async def test_goal_runner_resume_skips_completed_checkpoint_steps(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.intent.goal_runner import save_goal_checkpoint
        from python_langgraph.orchestrator_result import OrchestratorResult

        with tempfile.TemporaryDirectory() as tmp:
            work_path = Path(tmp)
            self._write_empty_work(work_path)
            (work_path / "worldviews.json").write_text(
                json.dumps({"wv": {"rules": ["源场存在"]}}, ensure_ascii=False),
                encoding="utf-8",
            )
            save_goal_checkpoint(work_path, {
                "status": "failed",
                "user_message": "写第一章",
                "completed_steps": ["generate_worldview"],
                "skipped_steps": [],
                "failed_step": "generate_roles",
                "goal_plan": {},
            })

            class FakeOrchestrator:
                def __init__(self, root):
                    self.model_config = {}
                    self.root = root
                    self.calls = []

                async def process_user_input(self, user_input, context=None, override_intent=None):
                    self.calls.append(override_intent)
                    if override_intent == "generate_roles":
                        (self.root / "characters.json").write_text(
                            json.dumps({"hero": {"name": "林川"}}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_outline":
                        (self.root / "outline.json").write_text(
                            json.dumps({"items": [{"order": 1, "title": "第一章"}]}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_timeline":
                        (self.root / "timelines.json").write_text(
                            json.dumps({"plot_timeline": [{"chapter": 1, "event": "异常出现"}]}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    return OrchestratorResult(
                        success=True,
                        intent=override_intent,
                        output={"raw_response": f"done:{override_intent}"},
                        metadata={},
                    )

            orch = FakeOrchestrator(work_path)
            result = await GoalRunner(orch).run(
                "ignored",
                {
                    "runtime_entrypoint": "python_cli",
                    "work_path": str(work_path),
                    "resume_goal_run": True,
                    "roles": "{}",
                    "worldview": "{}",
                    "timeline": "{}",
                    "outline": '{"items":[]}',
                    "chapters": [],
                },
            )

            self.assertTrue(result.success)
            self.assertEqual(orch.calls, [
                "generate_roles",
                "generate_outline",
                "generate_timeline",
                "write_chapter",
            ])
            self.assertEqual(result.metadata["goal_resume"]["skipped_completed_steps"], ["generate_worldview"])

    async def test_goal_runner_resume_reruns_checkpoint_step_when_state_is_missing(self):
        from python_langgraph.intent.goal_runner import GoalRunner
        from python_langgraph.intent.goal_runner import save_goal_checkpoint
        from python_langgraph.orchestrator_result import OrchestratorResult

        with tempfile.TemporaryDirectory() as tmp:
            work_path = Path(tmp)
            self._write_empty_work(work_path)
            save_goal_checkpoint(work_path, {
                "status": "failed",
                "user_message": "写第一章",
                "completed_steps": ["generate_worldview"],
                "skipped_steps": [],
                "failed_step": "generate_roles",
                "goal_plan": {},
            })

            class FakeOrchestrator:
                def __init__(self, root):
                    self.model_config = {}
                    self.root = root
                    self.calls = []

                async def process_user_input(self, user_input, context=None, override_intent=None):
                    self.calls.append(override_intent)
                    if override_intent == "generate_worldview":
                        (self.root / "worldviews.json").write_text(
                            json.dumps({"wv": {"rules": ["源场存在"]}}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_roles":
                        (self.root / "characters.json").write_text(
                            json.dumps({"hero": {"name": "林川"}}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_outline":
                        (self.root / "outline.json").write_text(
                            json.dumps({"items": [{"order": 1, "title": "第一章"}]}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    elif override_intent == "generate_timeline":
                        (self.root / "timelines.json").write_text(
                            json.dumps({"plot_timeline": [{"chapter": 1, "event": "异常出现"}]}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    return OrchestratorResult(
                        success=True,
                        intent=override_intent,
                        output={"raw_response": f"done:{override_intent}"},
                        metadata={},
                    )

            orch = FakeOrchestrator(work_path)
            result = await GoalRunner(orch).run(
                "ignored",
                {
                    "runtime_entrypoint": "python_cli",
                    "work_path": str(work_path),
                    "resume_goal_run": True,
                    "roles": "{}",
                    "worldview": "{}",
                    "timeline": "{}",
                    "outline": '{"items":[]}',
                    "chapters": [],
                },
            )

            self.assertTrue(result.success)
            self.assertEqual(orch.calls, [
                "generate_worldview",
                "generate_roles",
                "generate_outline",
                "generate_timeline",
                "write_chapter",
            ])
            self.assertEqual(result.metadata["goal_resume"]["skipped_completed_steps"], [])

    def _write_empty_work(self, work_path: Path) -> None:
        (work_path / ".novel").mkdir(parents=True)
        (work_path / ".novel" / "meta.json").write_text(
            json.dumps({"id": "work-test", "title": "源", "genre": "科幻"}, ensure_ascii=False),
            encoding="utf-8",
        )
        (work_path / "characters.json").write_text("{}", encoding="utf-8")
        (work_path / "worldviews.json").write_text("{}", encoding="utf-8")
        (work_path / "timelines.json").write_text(
            json.dumps({"plot_timeline": []}, ensure_ascii=False),
            encoding="utf-8",
        )
        (work_path / "outline.json").write_text(
            json.dumps({"items": []}, ensure_ascii=False),
            encoding="utf-8",
        )
        (work_path / "chapters").mkdir()


if __name__ == "__main__":
    unittest.main()
