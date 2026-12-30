#!/usr/bin/env python3
"""Lightweight tests for the chapter pipeline executor.

Run:
    python3 -m unittest python_langgraph.tests.test_chapter_pipeline_executor
"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from python_langgraph.chapter_pipeline import ChapterPipelineContext, ChapterPipelineExecutor
from python_langgraph.chapter_pipeline.models import (
    ChapterContextResult,
    ChapterPlanningResult,
    ChapterPostProcessResult,
    ChapterPreparationResult,
    ChapterWritingResult,
)
from python_langgraph.chapter_pipeline.preparation import ChapterPreparationPipeline
from python_langgraph.pipeline_mixin import PipelineMethodsMixin


class _FakeOrchestrator:
    def __init__(self):
        self.saved_artifacts = []

    def _save_engine_artifact(self, artifact_type, data, chapter_id=None, summary=""):
        self.saved_artifacts.append(
            {
                "artifact_type": artifact_type,
                "data": data,
                "chapter_id": chapter_id,
                "summary": summary,
            }
        )


class _FakeResult:
    def __init__(self, stage_name):
        self.stage_name = stage_name
        self.success = True
        self.output = {"stage": stage_name}

    def to_artifact(self):
        return {"stage": self.stage_name}


class _FakeStage:
    def __init__(self, stage_name, calls):
        self.stage_name = stage_name
        self.calls = calls

    async def run(self, ctx):
        self.calls.append(self.stage_name)
        if self.stage_name == "chapter_preparation":
            ctx.preparation = SimpleNamespace(chapter_id=7)
        return _FakeResult(self.stage_name)


class _QualityPostprocessStage:
    def __init__(self, calls):
        self.calls = calls

    async def run(self, ctx):
        self.calls.append("chapter_postprocess")
        result = ChapterPostProcessResult(
            success=True,
            output={
                "stage": "chapter_postprocess",
                "chapter_quality": {
                    "score": 72,
                    "grade": "C",
                    "review_required": True,
                    "humanization": {"score": 72, "issues": [{"type": "weak_character_presence"}]},
                },
            },
            steps=[],
        )
        ctx.postprocess = result
        return result


class _FailingStage:
    async def run(self, ctx):
        raise RuntimeError("stage exploded")


class ChapterPipelineExecutorTest(unittest.IsolatedAsyncioTestCase):
    async def test_execute_runs_stages_and_records_artifacts(self):
        orch = _FakeOrchestrator()
        executor = ChapterPipelineExecutor(orch)
        calls = []
        executor.preparation = _FakeStage("chapter_preparation", calls)
        executor.planning = _FakeStage("chapter_planning", calls)
        executor.context = _FakeStage("chapter_context", calls)
        executor.writing = _FakeStage("chapter_writing", calls)
        executor.postprocess = _FakeStage("chapter_postprocess", calls)

        ctx = ChapterPipelineContext(
            work_id="work-1",
            user_message="写第一章",
            model_config={},
            raw_context={"chapter_id": "7"},
        )

        result = await executor.execute(ctx)

        self.assertEqual(
            calls,
            [
                "chapter_preparation",
                "chapter_planning",
                "chapter_context",
                "chapter_writing",
                "chapter_postprocess",
            ],
        )
        self.assertTrue(result["success"])
        self.assertEqual(result["output"], {"stage": "chapter_postprocess"})
        self.assertEqual(result["metadata"]["chapter_id"], 7)
        expected_artifacts = calls + ["pipeline_metrics", "pipeline_summary"]
        self.assertEqual(result["metadata"]["pipeline_artifacts"], expected_artifacts)
        self.assertEqual(result["metadata"]["pipeline_stage_count"], len(expected_artifacts))
        self.assertEqual(result["metadata"]["pipeline_slowest_stage"] in calls, True)
        self.assertEqual(len(result["metadata"]["pipeline_metrics"]), len(calls))
        self.assertGreaterEqual(result["metadata"]["pipeline_total_duration_ms"], 0)
        self.assertTrue(result["metadata"]["pipeline_summary"]["success"])
        self.assertEqual(result["metadata"]["pipeline_summary"]["stage_count"], len(calls))
        self.assertEqual(result["metadata"]["pipeline_summary"]["artifact_count"], len(expected_artifacts))
        self.assertEqual(result["metadata"]["pipeline_summary"]["artifacts"], expected_artifacts)
        self.assertEqual(list(ctx.artifacts.keys()), expected_artifacts)
        self.assertEqual([a["artifact_type"] for a in orch.saved_artifacts], expected_artifacts)
        self.assertTrue(all(a["chapter_id"] == 7 for a in orch.saved_artifacts))

    async def test_stage_metrics_include_llm_usage_delta(self):
        orch = _FakeOrchestrator()
        executor = ChapterPipelineExecutor(orch)
        calls = []
        executor.preparation = _FakeStage("chapter_preparation", calls)
        executor.planning = _FakeStage("chapter_planning", calls)
        executor.context = _FakeStage("chapter_context", calls)
        executor.writing = _FakeStage("chapter_writing", calls)
        executor.postprocess = _FakeStage("chapter_postprocess", calls)
        snapshots = [
            {"call_count": i, "total_tokens": i * 10, "input_tokens": i * 6, "output_tokens": i * 4}
            for i in range(10)
        ]

        ctx = ChapterPipelineContext(
            work_id="work-1",
            user_message="写第一章",
            model_config={},
            raw_context={"chapter_id": "7"},
        )
        with patch("python_langgraph.chapter_pipeline.executor.get_token_usage_totals", side_effect=snapshots):
            result = await executor.execute(ctx)

        first_metric = result["metadata"]["pipeline_metrics"][0]
        self.assertEqual(first_metric["usage_delta"]["call_count"], 1)
        self.assertEqual(first_metric["usage_delta"]["total_tokens"], 10)
        self.assertEqual(first_metric["budget_check"]["status"], "ok")

    async def test_stage_metrics_include_budget_warnings(self):
        orch = _FakeOrchestrator()
        executor = ChapterPipelineExecutor(orch)
        calls = []
        executor.preparation = _FakeStage("chapter_preparation", calls)
        executor.planning = _FakeStage("chapter_planning", calls)
        executor.context = _FakeStage("chapter_context", calls)
        executor.writing = _FakeStage("chapter_writing", calls)
        executor.postprocess = _FakeStage("chapter_postprocess", calls)
        snapshots = [
            {"call_count": 0, "total_tokens": 0},
            {"call_count": 1, "total_tokens": 12},
            {"call_count": 1, "total_tokens": 12},
            {"call_count": 1, "total_tokens": 12},
            {"call_count": 1, "total_tokens": 12},
            {"call_count": 1, "total_tokens": 12},
            {"call_count": 1, "total_tokens": 12},
            {"call_count": 1, "total_tokens": 12},
            {"call_count": 1, "total_tokens": 12},
            {"call_count": 1, "total_tokens": 12},
        ]

        ctx = ChapterPipelineContext(
            work_id="work-1",
            user_message="写第一章",
            model_config={"novel_budget": {"stage_limits": {"preparation": {"soft": 10, "hard": 50}}}},
            raw_context={"chapter_id": "7"},
        )
        with patch("python_langgraph.chapter_pipeline.executor.get_token_usage_totals", side_effect=snapshots):
            result = await executor.execute(ctx)

        first_metric = result["metadata"]["pipeline_metrics"][0]
        self.assertEqual(first_metric["budget_check"]["status"], "warn")
        self.assertEqual(result["metadata"]["pipeline_summary"]["budget_warn_count"], 1)
        self.assertEqual(ctx.issues[0].code, "stage_budget_warn")
        self.assertEqual(ctx.issues[0].severity, "warning")

    async def test_stage_budget_hard_limit_fails_pipeline_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = _FakeOrchestrator()
            executor = ChapterPipelineExecutor(orch)
            calls = []
            executor.preparation = _FakeStage("chapter_preparation", calls)
            executor.planning = _FakeStage("chapter_planning", calls)
            executor.context = _FakeStage("chapter_context", calls)
            executor.writing = _FakeStage("chapter_writing", calls)
            executor.postprocess = _FakeStage("chapter_postprocess", calls)
            snapshots = [
                {"call_count": 0, "total_tokens": 0},
                {"call_count": 0, "total_tokens": 0},
                {"call_count": 0, "total_tokens": 0},
                {"call_count": 1, "total_tokens": 20},
            ]
            ctx = ChapterPipelineContext(
                work_id="work-1",
                user_message="写第七章",
                model_config={"novel_budget": {"stage_limits": {"planning": 10}}},
                raw_context={"chapter_id": "7", "work_path": tmp},
            )

            with patch("python_langgraph.chapter_pipeline.executor.get_token_usage_totals", side_effect=snapshots):
                with self.assertRaisesRegex(RuntimeError, "token budget exceeded"):
                    await executor.execute(ctx)

            self.assertEqual(ctx.stage_metrics[-1].stage, "chapter_planning")
            self.assertFalse(ctx.stage_metrics[-1].success)
            self.assertEqual(ctx.stage_metrics[-1].budget_check["status"], "blocked")
            self.assertEqual(ctx.issues[-1].code, "stage_budget_exceeded")
            checkpoint = Path(tmp) / ".novel" / "pipeline_checkpoints" / "chapter_007.json"
            data = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "failed")
            self.assertEqual(data["last_error"]["error_type"], "StageBudgetExceeded")
            self.assertEqual(data["summary"]["budget_blocked_count"], 1)

    async def test_execute_records_failure_artifact(self):
        orch = _FakeOrchestrator()
        executor = ChapterPipelineExecutor(orch)
        calls = []
        executor.preparation = _FakeStage("chapter_preparation", calls)
        executor.planning = _FailingStage()

        ctx = ChapterPipelineContext(
            work_id="work-1",
            user_message="写第一章",
            model_config={},
            raw_context={"chapter_id": "7"},
        )

        with self.assertRaises(RuntimeError):
            await executor.execute(ctx)

        self.assertIn("chapter_preparation", ctx.artifacts)
        self.assertIn("chapter_pipeline_error", ctx.artifacts)
        error = ctx.artifacts["chapter_pipeline_error"]
        self.assertEqual(error["failed_stage"], "chapter_planning")
        self.assertEqual(error["error_type"], "RuntimeError")
        self.assertEqual(
            [a["artifact_type"] for a in orch.saved_artifacts],
            [
                "chapter_preparation",
                "chapter_pipeline_error",
                "pipeline_metrics",
                "pipeline_issues",
                "pipeline_summary",
            ],
        )
        self.assertEqual(orch.saved_artifacts[-1]["chapter_id"], 7)
        self.assertEqual(ctx.artifacts["pipeline_issues"]["issue_count"], 1)
        self.assertEqual(ctx.artifacts["pipeline_issues"]["issues"][0]["code"], "stage_failed")
        self.assertEqual(ctx.artifacts["pipeline_metrics"]["stage_count"], 2)
        self.assertEqual(ctx.artifacts["pipeline_metrics"]["failure_count"], 1)
        self.assertFalse(ctx.artifacts["pipeline_summary"]["success"])
        self.assertEqual(ctx.artifacts["pipeline_summary"]["issue_count"], 1)
        self.assertEqual(
            ctx.artifacts["pipeline_summary"]["artifacts"],
            [
                "chapter_preparation",
                "chapter_pipeline_error",
                "pipeline_metrics",
                "pipeline_issues",
                "pipeline_summary",
            ],
        )

    async def test_execute_writes_pipeline_checkpoint_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = _FakeOrchestrator()
            executor = ChapterPipelineExecutor(orch)
            calls = []
            executor.preparation = _FakeStage("chapter_preparation", calls)
            executor.planning = _FakeStage("chapter_planning", calls)
            executor.context = _FakeStage("chapter_context", calls)
            executor.writing = _FakeStage("chapter_writing", calls)
            executor.postprocess = _FakeStage("chapter_postprocess", calls)

            ctx = ChapterPipelineContext(
                work_id="work-1",
                user_message="写第七章",
                model_config={},
                raw_context={"chapter_id": "7", "work_path": tmp},
            )

            result = await executor.execute(ctx)

            checkpoint = Path(result["metadata"]["pipeline_checkpoint_path"])
            self.assertTrue(checkpoint.exists())
            data = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "completed")
            self.assertIn("updated_at", data)
            self.assertEqual(data["user_message"], "写第七章")
            self.assertTrue(data["resume_supported"])
            self.assertEqual(data["resume_strategy"], "restart_chapter_pipeline")
            self.assertEqual(data["chapter_id"], 7)
            self.assertEqual(data["completed_stages"], calls)
            self.assertEqual(data["failed_stages"], [])
            self.assertEqual(data["last_error"], {})

    async def test_checkpoint_and_metadata_expose_chapter_quality(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = _FakeOrchestrator()
            executor = ChapterPipelineExecutor(orch)
            calls = []
            executor.preparation = _FakeStage("chapter_preparation", calls)
            executor.planning = _FakeStage("chapter_planning", calls)
            executor.context = _FakeStage("chapter_context", calls)
            executor.writing = _FakeStage("chapter_writing", calls)
            executor.postprocess = _QualityPostprocessStage(calls)

            ctx = ChapterPipelineContext(
                work_id="work-1",
                user_message="写第七章",
                model_config={},
                raw_context={"chapter_id": "7", "work_path": tmp},
            )

            result = await executor.execute(ctx)

            self.assertEqual(result["metadata"]["chapter_quality"]["score"], 72)
            self.assertTrue(result["metadata"]["chapter_quality"]["review_required"])
            checkpoint = Path(result["metadata"]["pipeline_checkpoint_path"])
            data = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(data["chapter_quality"]["grade"], "C")
            self.assertEqual(data["chapter_quality"]["humanization"]["score"], 72)

    async def test_failure_writes_pipeline_checkpoint_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = _FakeOrchestrator()
            executor = ChapterPipelineExecutor(orch)
            calls = []
            executor.preparation = _FakeStage("chapter_preparation", calls)
            executor.planning = _FailingStage()

            ctx = ChapterPipelineContext(
                work_id="work-1",
                user_message="写第七章",
                model_config={},
                raw_context={"chapter_id": "7", "work_path": tmp},
            )

            with self.assertRaises(RuntimeError):
                await executor.execute(ctx)

            checkpoint = Path(tmp) / ".novel" / "pipeline_checkpoints" / "chapter_007.json"
            self.assertTrue(checkpoint.exists())
            data = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "failed")
            self.assertEqual(data["current_stage"], "chapter_planning")
            self.assertEqual(data["completed_stages"], ["chapter_preparation"])
            self.assertEqual(data["failed_stages"], ["chapter_planning"])
            self.assertEqual(data["last_error"]["error_type"], "RuntimeError")
            self.assertEqual(data["last_error"]["error"], "stage exploded")

    def test_checkpoint_path_parses_chinese_chapter_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor = ChapterPipelineExecutor(_FakeOrchestrator())
            ctx = ChapterPipelineContext(
                work_id="work-1",
                user_message="写第十二章",
                model_config={},
                raw_context={"chapter_id": "第12章", "work_path": tmp},
            )

            path = executor._checkpoint_file_path(ctx)

            self.assertEqual(path.name, "chapter_012.json")

    async def test_execute_resumes_completed_stages_from_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / ".novel" / "pipeline_checkpoints" / "chapter_007.json"
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_text(
                json.dumps({
                    "chapter_id": 7,
                    "status": "failed",
                    "current_stage": "chapter_postprocess",
                    "completed_stages": [
                        "chapter_preparation",
                        "chapter_planning",
                        "chapter_context",
                        "chapter_writing",
                    ],
                    "resume_state": {
                        "chapter_preparation": {
                            "chapter_id": 7,
                            "chapter_outline": "恢复大纲",
                            "timeline_hint": "",
                            "generation_mode": "fast",
                        },
                        "chapter_planning": {
                            "character_names": ["林墨"],
                            "character_states": {},
                            "relationships": {},
                            "scenes_dicts": [],
                            "canon_plan": {},
                        },
                        "chapter_context": {
                            "prompt": "恢复上下文",
                            "user_request": "写第七章",
                            "legacy_fields": {"novel_genre": "都市", "current_chapter_title": "第七章"},
                        },
                        "chapter_writing": {
                            "chapter_output": {
                                "title": "第七章",
                                "content": "恢复正文",
                                "summary": "恢复摘要",
                                "word_count": 4,
                                "tension_change": 1,
                            }
                        },
                    },
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            orch = _FakeOrchestrator()
            executor = ChapterPipelineExecutor(orch)
            calls = []
            executor.preparation = _FakeStage("chapter_preparation", calls)
            executor.planning = _FakeStage("chapter_planning", calls)
            executor.context = _FakeStage("chapter_context", calls)
            executor.writing = _FakeStage("chapter_writing", calls)
            executor.postprocess = _FakeStage("chapter_postprocess", calls)
            ctx = ChapterPipelineContext(
                work_id="work-1",
                user_message="写第七章",
                model_config={},
                raw_context={
                    "chapter_id": "7",
                    "work_path": tmp,
                    "resume_from_checkpoint": True,
                    "resume_checkpoint_path": str(checkpoint),
                },
            )

            result = await executor.execute(ctx)

            self.assertEqual(calls, ["chapter_postprocess"])
            self.assertTrue(result["success"])
            self.assertTrue(all(m.resumed for m in ctx.stage_metrics[:4]))
            self.assertFalse(ctx.stage_metrics[-1].resumed)

    async def test_kill_midway_then_resume_from_real_checkpoint(self):
        """v7.2 P8: a real mid-pipeline failure writes a checkpoint whose
        resume_state round-trips, so a fresh run skips completed stages and
        only re-runs the incomplete ones."""

        def make_prep():
            return ChapterPreparationResult(
                chapter_id=7, chapter_outline="第七章大纲", timeline_hint="",
                story_state=None, working_memory="工作记忆", memory_context="记忆上下文",
                generation_mode="fast",
            )

        def make_planning():
            return ChapterPlanningResult(character_names=["林墨"], chapter_goal="揭示真相")

        def make_context():
            optimized = SimpleNamespace(
                to_prompt_string=lambda: "恢复上下文",
                work_id="work-1", novel_title="测试", novel_genre="都市",
                current_chapter_title="第七章", behavior_constraints="", tension_target=50,
                budget=8000, total_estimated_tokens=100,
            )
            return ChapterContextResult(optimized_context=optimized, user_request="写第七章")

        def make_writing():
            output = SimpleNamespace(title="第七章", content="正文正文", summary="摘要",
                                     word_count=4, tension_change=1, characters_involved=["林墨"])
            return ChapterWritingResult(chapter_output=output)

        class _RealStage:
            def __init__(self, name, calls, factory, ctx_attr, fail=False):
                self.name, self.calls, self.factory = name, calls, factory
                self.ctx_attr, self.fail = ctx_attr, fail

            async def run(self, ctx):
                self.calls.append(self.name)
                if self.fail:
                    raise RuntimeError("killed mid-generation")
                result = self.factory()
                setattr(ctx, self.ctx_attr, result)
                return result

        with tempfile.TemporaryDirectory() as tmp:
            # --- Run 1: fails at chapter_writing (the "kill") ---
            orch1 = _FakeOrchestrator()
            ex1 = ChapterPipelineExecutor(orch1)
            calls1 = []
            ex1.preparation = _RealStage("chapter_preparation", calls1, make_prep, "preparation")
            ex1.planning = _RealStage("chapter_planning", calls1, make_planning, "planning")
            ex1.context = _RealStage("chapter_context", calls1, make_context, "context_result")
            ex1.writing = _RealStage("chapter_writing", calls1, make_writing, "writing", fail=True)
            ctx1 = ChapterPipelineContext(
                work_id="work-1", user_message="写第七章", model_config={},
                raw_context={"chapter_id": "7", "work_path": tmp},
            )
            with self.assertRaises(RuntimeError):
                await ex1.execute(ctx1)

            checkpoint = Path(tmp) / ".novel" / "pipeline_checkpoints" / "chapter_007.json"
            data = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "failed")
            self.assertEqual(data["current_stage"], "chapter_writing")
            self.assertEqual(
                data["completed_stages"],
                ["chapter_preparation", "chapter_planning", "chapter_context"],
            )
            # the checkpoint carries resume_state for the completed stages
            self.assertEqual(data["resume_state"]["chapter_preparation"]["chapter_outline"], "第七章大纲")
            self.assertEqual(data["resume_state"]["chapter_planning"]["character_names"], ["林墨"])
            self.assertNotIn("chapter_writing", data["resume_state"])

            # --- Run 2: resume from the real checkpoint; writing now succeeds ---
            orch2 = _FakeOrchestrator()
            ex2 = ChapterPipelineExecutor(orch2)
            calls2 = []
            ex2.preparation = _RealStage("chapter_preparation", calls2, make_prep, "preparation")
            ex2.planning = _RealStage("chapter_planning", calls2, make_planning, "planning")
            ex2.context = _RealStage("chapter_context", calls2, make_context, "context_result")
            ex2.writing = _RealStage("chapter_writing", calls2, make_writing, "writing")
            ex2.postprocess = _FakeStage("chapter_postprocess", calls2)
            ctx2 = ChapterPipelineContext(
                work_id="work-1", user_message="写第七章", model_config={},
                raw_context={
                    "chapter_id": "7", "work_path": tmp,
                    "resume_from_checkpoint": True,
                    "resume_checkpoint_path": str(checkpoint),
                },
            )
            result = await ex2.execute(ctx2)

            # only the incomplete stages re-ran; completed stages were skipped
            self.assertEqual(calls2, ["chapter_writing", "chapter_postprocess"])
            self.assertTrue(result["success"])
            resumed = {m.stage: m.resumed for m in ctx2.stage_metrics}
            self.assertTrue(resumed["chapter_preparation"])
            self.assertTrue(resumed["chapter_planning"])
            self.assertTrue(resumed["chapter_context"])
            self.assertFalse(resumed["chapter_writing"])
            # restored state came from the real round-trip, not re-computation
            self.assertEqual(ctx2.preparation.chapter_outline, "第七章大纲")
            self.assertEqual(ctx2.planning.character_names, ["林墨"])
            # the resumed run's final checkpoint is marked completed
            final = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(final["status"], "completed")

    def test_preparation_parses_flexible_chapter_ids(self):
        pipeline = ChapterPreparationPipeline(orchestrator=object())

        self.assertEqual(pipeline._parse_chapter_id("1"), 1)
        self.assertEqual(pipeline._parse_chapter_id("第12章"), 12)
        self.assertEqual(pipeline._parse_chapter_id("第五章"), 5)
        self.assertEqual(pipeline._parse_chapter_id("chapter_03"), 3)
        self.assertEqual(pipeline._parse_chapter_id(4), 4)
        self.assertEqual(pipeline._parse_chapter_id(None), 1)
        self.assertEqual(pipeline._parse_chapter_id(""), 1)
        self.assertEqual(pipeline._parse_chapter_id("序章"), 1)

    def test_pipeline_extracts_chapter_id_from_user_message_or_outline_index(self):
        mixin = PipelineMethodsMixin()

        from_message, _, _ = mixin._pipeline_extract_chapter_info(
            {"chapter_outline": "第十章大纲"},
            "写第10章（共需15章）",
        )
        from_outline_index, _, _ = mixin._pipeline_extract_chapter_info(
            {"_outline_item_index": 5, "chapter_outline": "第六章大纲"},
            "继续",
        )
        from_title, _, _ = mixin._pipeline_extract_chapter_info(
            {"chapter_title": "第五章 维度排异与手工回路", "chapter_outline": "第五章大纲"},
            "继续",
        )
        from_explicit_message, _, _ = mixin._pipeline_extract_chapter_info(
            {
                "chapter_id": 6,
                "chapter_index": 6,
                "_outline_item_index": 5,
                "chapter_outline": "第五章大纲",
            },
            "写第5章（共需5章）",
        )
        from_total_only, _, _ = mixin._pipeline_extract_chapter_info(
            {"chapter_id": 4, "chapter_outline": "第四章大纲"},
            "继续写下一章（共需5章）",
        )

        self.assertEqual(from_message, 10)
        self.assertEqual(from_outline_index, 6)
        self.assertEqual(from_title, 5)
        self.assertEqual(from_explicit_message, 5)
        self.assertEqual(from_total_only, 4)


if __name__ == "__main__":
    unittest.main()


class _HangingStage:
    async def run(self, ctx):
        await asyncio.sleep(30)


class StaleCheckpointRecoveryTest(unittest.IsolatedAsyncioTestCase):
    """test9 regression: chapter_005.json stayed status=running for 6+ hours
    after the process died mid-stage; nothing ever marked it failed and the
    Electron path has no CLI-style stale detection."""

    def _write_checkpoint(self, folder, chapter, status, updated_at):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"chapter_{chapter:03d}.json"
        path.write_text(json.dumps({
            "schema_version": "1.1",
            "updated_at": updated_at,
            "status": status,
            "chapter_id": chapter,
            "resume_state": {"chapter_preparation": {"chapter_id": chapter}},
        }, ensure_ascii=False), encoding="utf-8")
        return path

    async def test_execute_sweeps_stale_running_checkpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / ".novel" / "pipeline_checkpoints"
            stale = self._write_checkpoint(folder, 5, "running", "2026-07-09T10:07:25")
            fresh = self._write_checkpoint(
                folder, 6, "running", datetime.now().isoformat(timespec="seconds"))
            done = self._write_checkpoint(folder, 4, "completed", "2026-07-09T10:00:00")

            orch = _FakeOrchestrator()
            executor = ChapterPipelineExecutor(orch)
            calls = []
            executor.preparation = _FakeStage("chapter_preparation", calls)
            executor.planning = _FakeStage("chapter_planning", calls)
            executor.context = _FakeStage("chapter_context", calls)
            executor.writing = _FakeStage("chapter_writing", calls)
            executor.postprocess = _FakeStage("chapter_postprocess", calls)
            ctx = ChapterPipelineContext(
                work_id="w", user_message="写第七章", model_config={},
                raw_context={"chapter_id": "7", "work_path": tmp},
            )

            await executor.execute(ctx)

            stale_data = json.loads(stale.read_text(encoding="utf-8"))
            self.assertEqual(stale_data["status"], "failed")
            self.assertIn("stale", str(stale_data.get("last_error", "")).lower())
            # resume state must survive the sweep so the chapter can be re-run
            self.assertIn("chapter_preparation", stale_data.get("resume_state", {}))
            # fresh running + completed checkpoints must be untouched
            self.assertEqual(json.loads(fresh.read_text(encoding="utf-8"))["status"], "running")
            self.assertEqual(json.loads(done.read_text(encoding="utf-8"))["status"], "completed")


class StageTimeoutTest(unittest.IsolatedAsyncioTestCase):
    async def test_hung_stage_times_out_and_persists_failed_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = _FakeOrchestrator()
            executor = ChapterPipelineExecutor(orch)
            calls = []
            executor.preparation = _FakeStage("chapter_preparation", calls)
            executor.planning = _HangingStage()
            ctx = ChapterPipelineContext(
                work_id="w", user_message="写第七章",
                model_config={"stage_timeout_seconds": 0.05},
                raw_context={"chapter_id": "7", "work_path": tmp},
            )

            with self.assertRaises(asyncio.TimeoutError):
                await executor.execute(ctx)

            checkpoint = Path(tmp) / ".novel" / "pipeline_checkpoints" / "chapter_007.json"
            self.assertTrue(checkpoint.exists())
            data = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "failed")


class _EventCollectingOrchestrator(_FakeOrchestrator):
    def __init__(self):
        super().__init__()
        self.emitted_events = []

    async def _emit_progress(self, event):
        self.emitted_events.append(event)


class _QualityEventPostprocessStage:
    async def run(self, ctx):
        result = ChapterPostProcessResult(
            success=True,
            output={
                "chapter_quality": {
                    "score": 86,
                    "grade": "B",
                    "review_required": False,
                },
            },
            steps=[
                {"name": "auto_revision", "success": True, "accepted": True,
                 "old_score": 70, "new_score": 86},
            ],
        )
        ctx.postprocess = result
        return result


class ChapterQualityEventTest(unittest.IsolatedAsyncioTestCase):
    async def test_execute_emits_chapter_quality_event_with_usage_and_revision(self):
        orch = _EventCollectingOrchestrator()
        executor = ChapterPipelineExecutor(orch)
        calls = []
        executor.preparation = _FakeStage("chapter_preparation", calls)
        executor.planning = _FakeStage("chapter_planning", calls)
        executor.context = _FakeStage("chapter_context", calls)
        executor.writing = _FakeStage("chapter_writing", calls)
        executor.postprocess = _QualityEventPostprocessStage()

        ctx = ChapterPipelineContext(
            work_id="work-1",
            user_message="写第一章",
            model_config={},
            raw_context={"chapter_id": "7"},
        )

        await executor.execute(ctx)

        events = [e for e in orch.emitted_events if e.get("type") == "chapter_quality"]
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["chapter_id"], 7)
        self.assertEqual(event["score"], 86)
        self.assertEqual(event["grade"], "B")
        self.assertFalse(event["review_required"])
        self.assertEqual(event["auto_revision"]["old_score"], 70)
        self.assertEqual(event["auto_revision"]["new_score"], 86)
        self.assertTrue(event["auto_revision"]["accepted"])
        # message 含章节号、等级、修文结果
        self.assertIn("第7章", event["message"])
        self.assertIn("B(86/100)", event["message"])
        self.assertIn("70→86", event["message"])

    async def test_execute_without_emit_progress_still_succeeds(self):
        """orch 无 _emit_progress（如 CLI/测试路径）时事件跳过，管线不受影响。"""
        orch = _FakeOrchestrator()
        executor = ChapterPipelineExecutor(orch)
        calls = []
        executor.preparation = _FakeStage("chapter_preparation", calls)
        executor.planning = _FakeStage("chapter_planning", calls)
        executor.context = _FakeStage("chapter_context", calls)
        executor.writing = _FakeStage("chapter_writing", calls)
        executor.postprocess = _QualityEventPostprocessStage()

        ctx = ChapterPipelineContext(
            work_id="work-1",
            user_message="写第一章",
            model_config={},
            raw_context={"chapter_id": "7"},
        )

        result = await executor.execute(ctx)
        self.assertTrue(result["success"])
