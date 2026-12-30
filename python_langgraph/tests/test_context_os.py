#!/usr/bin/env python3
"""Tests for Context OS layered prompt assembly."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class ContextOSTest(unittest.TestCase):
    def test_context_packet_keeps_stable_layers_and_trims_discardable_layers(self):
        from python_langgraph.context_os import ContextLayer, ContextPacket

        packet = ContextPacket(
            stage="chapter_writing",
            layers=[
                ContextLayer(name="system_prompt", content="系统提示", priority=0, stable=True, discardable=False),
                ContextLayer(name="working_set", content="当前任务" * 40, priority=1, stable=False, discardable=False),
                ContextLayer(name="recent_tool_results", content="工具输出" * 200, priority=5, discardable=True),
            ],
            token_budget=40,
        )

        trimmed = packet.trim_to_budget()

        self.assertIn("system_prompt", [layer.name for layer in trimmed.layers])
        self.assertIn("working_set", [layer.name for layer in trimmed.layers])
        self.assertIn("recent_tool_results", trimmed.excluded_layers)
        self.assertLessEqual(trimmed.estimated_tokens, 40)

    def test_context_packet_reports_stable_prefix_cache_hint(self):
        from python_langgraph.context_os import ContextLayer, ContextPacket

        stable_layers = [
            ContextLayer(name="system_prompt", content="系统提示", priority=0, stable=True, discardable=False),
            ContextLayer(name="tool_definitions", content="工具定义", priority=0, stable=True, discardable=False),
            ContextLayer(name="long_term_memory", content="长期偏好", priority=1, stable=True, discardable=False),
        ]
        packet = ContextPacket(
            stage="chapter_writing",
            layers=[
                *stable_layers,
                ContextLayer(name="working_set", content="写第一章", priority=1, stable=False, discardable=False),
            ],
        )
        changed_dynamic = ContextPacket(
            stage="chapter_writing",
            layers=[
                *stable_layers,
                ContextLayer(name="working_set", content="写第二章", priority=1, stable=False, discardable=False),
            ],
        )

        _, _, metadata = packet.to_prompt_parts()
        _, _, changed_metadata = changed_dynamic.to_prompt_parts()
        hint = metadata["cache_hint"]

        self.assertEqual(hint["stable_layer_names"], ["system_prompt", "tool_definitions", "long_term_memory"])
        self.assertIn("working_set", hint["dynamic_layer_names"])
        self.assertEqual(len(hint["stable_prefix_key"]), 64)
        self.assertGreater(hint["stable_estimated_tokens"], 0)
        self.assertEqual(hint["stable_prefix_key"], changed_metadata["cache_hint"]["stable_prefix_key"])

    def test_prompt_registry_returns_stage_prompt_and_safe_default(self):
        from python_langgraph.context_os import PromptRegistry

        writing = PromptRegistry().get("chapter_writing")
        unknown = PromptRegistry().get("missing_stage")

        self.assertEqual(writing.stage, "chapter_writing")
        self.assertTrue(writing.stable)
        self.assertIn("小说", writing.system_prompt)
        self.assertEqual(unknown.stage, "default")
        self.assertIn("任务", unknown.system_prompt)

    def test_long_term_memory_loads_preferences_and_summarizes_canon(self):
        from python_langgraph.context_os import LongTermMemoryInjector

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            (root / "writing_preferences.json").write_text(
                json.dumps({"style": "克制、少解释", "forbidden": ["不要改公开世界观"]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (root / ".novel" / "canon_os.json").write_text(
                json.dumps({
                    "truth_nodes": [
                        {"id": "SOURCE", "title": "源", "actual_truth": "源是宇宙本源" * 100},
                    ],
                    "reader_knowledge": {"SOURCE": 0.1},
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            memory = LongTermMemoryInjector().load(root)

            self.assertIn("克制", memory.user_preferences)
            self.assertIn("不要改公开世界观", memory.forbidden_actions)
            self.assertIn("SOURCE", memory.canon_summary)
            self.assertLess(len(memory.canon_summary), 500)

    def test_history_compactor_preserves_failures_constraints_and_trims_large_fields(self):
        from python_langgraph.context_os import HistoryCompactor

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            goal_dir = root / ".novel" / "goal_runs"
            goal_dir.mkdir(parents=True, exist_ok=True)
            (goal_dir / "latest.json").write_text(
                json.dumps({
                    "status": "failed",
                    "user_message": "补隐藏世界观",
                    "failed_step": "update_canon",
                    "last_error": "写错文件",
                    "goal_request": {
                        "constraints": ["public_worldview_readonly"],
                        "forbidden_actions": ["modify_public_worldview"],
                    },
                    "huge": "x" * 5000,
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            summary = HistoryCompactor().compact(root)

            self.assertIn("failed", summary.summary_text)
            self.assertIn("update_canon", summary.summary_text)
            self.assertIn("public_worldview_readonly", summary.summary_text)
            self.assertLess(summary.estimated_tokens, 300)

    def test_history_compactor_persists_schema_versioned_summary(self):
        from python_langgraph.context_os import ContextAssembler, HistoryCompactor

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            goal_dir = root / ".novel" / "goal_runs"
            goal_dir.mkdir(parents=True, exist_ok=True)
            (goal_dir / "latest.json").write_text(
                json.dumps({"status": "completed", "user_message": "写第一章"}, ensure_ascii=False),
                encoding="utf-8",
            )

            summary = HistoryCompactor().compact_and_save(root)
            packet = ContextAssembler().build("chapter_writing", "继续", {"work_path": str(root)}, {})
            saved = json.loads((root / ".novel" / "context_os" / "history_summary.json").read_text(encoding="utf-8"))

            self.assertIn("写第一章", summary.summary_text)
            self.assertEqual(saved["schema_version"], "1.0")
            self.assertIn("compacted_history", [layer.name for layer in packet.layers])

    def test_retriever_uses_stage_specific_sources_without_leaking_hidden_truth_to_worldview(self):
        from python_langgraph.context_os import ContextRetriever

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            (root / "outline.json").write_text(json.dumps({"items": [{"order": 1, "title": "第一章"}]}, ensure_ascii=False), encoding="utf-8")
            (root / "timelines.json").write_text(json.dumps({"plot_timeline": [{"chapter": 1, "event": "异常"}]}, ensure_ascii=False), encoding="utf-8")
            (root / ".novel" / "canon_os.json").write_text(json.dumps({"truth_nodes": [{"id": "SECRET", "actual_truth": "隐藏真相"}]}, ensure_ascii=False), encoding="utf-8")
            (root / ".novel" / "world_os.json").write_text(json.dumps({"chapter": 5, "technology": {"technologies": {"源场跃迁": 20}}}, ensure_ascii=False), encoding="utf-8")
            for index in range(1, 6):
                (root / "chapters" / f"chapter_{index:03d}.json").write_text(
                    json.dumps({"order": f"第{index}章", "title": f"第{index}章", "content": f"正文{index}"}, ensure_ascii=False),
                    encoding="utf-8",
                )

            retriever = ContextRetriever()
            writing = retriever.retrieve("chapter_writing", root, {"chapter_id": 6})
            canon = retriever.retrieve("update_canon", root, {})
            worldview = retriever.retrieve("worldview_generation", root, {})

            writing_names = {layer.name for layer in writing}
            self.assertIn("chapter_outline", writing_names)
            self.assertIn("timeline_context", writing_names)
            self.assertIn("recent_chapters", writing_names)
            self.assertIn("world_state", writing_names)
            self.assertIn("canon_os", {layer.name for layer in canon})
            self.assertNotIn("隐藏真相", "\n".join(layer.content for layer in worldview))

    def test_retriever_prefers_semantic_recent_chapters_over_plain_recency(self):
        from python_langgraph.context_os import ContextRetriever

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            for index in range(1, 7):
                content = "火星社会主义体制冲突" if index == 1 else f"无关近况{index}"
                (root / "chapters" / f"chapter_{index:03d}.json").write_text(
                    json.dumps({"order": index, "title": f"第{index}章", "content": content}, ensure_ascii=False),
                    encoding="utf-8",
                )

            layers = ContextRetriever().retrieve(
                "chapter_writing",
                root,
                {"chapter_id": 7, "user_message": "继续写火星体制冲突"},
            )
            recent = next(layer for layer in layers if layer.name == "recent_chapters")

            self.assertIn("火星社会主义体制冲突", recent.content)

    def test_retriever_injects_pinned_artifacts_and_skips_expired_pins(self):
        from python_langgraph.context_os import ContextRetriever

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            context_dir = root / ".novel" / "context_os"
            context_dir.mkdir(parents=True, exist_ok=True)
            (context_dir / "pins.json").write_text(
                json.dumps({
                    "pins": [
                        {
                            "name": "must_read_source",
                            "content": "本章必须读入：源场异常编号 CW-1999。",
                            "source": "manual",
                            "stages": ["chapter_writing"],
                            "expires_after_chapter": 6,
                        }
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            active = ContextRetriever().retrieve("chapter_writing", root, {"chapter_id": 5})
            expired = ContextRetriever().retrieve("chapter_writing", root, {"chapter_id": 8})

            self.assertIn("pinned_artifact:must_read_source", [layer.name for layer in active])
            self.assertIn("CW-1999", "\n".join(layer.content for layer in active))
            self.assertNotIn("pinned_artifact:must_read_source", [layer.name for layer in expired])

    def test_tool_result_reducer_keeps_errors_and_drops_large_payloads(self):
        from python_langgraph.context_os import ToolResultReducer

        reduced = ToolResultReducer(max_chars=240).reduce({
            "status": "failed",
            "failed_step": "write_chapter",
            "last_error": "模型超时",
            "raw_response": "x" * 5000,
            "metadata": {"pipeline_issues": [{"code": "bad", "message": "问题"}]},
        })

        self.assertIn("模型超时", reduced.content)
        self.assertIn("write_chapter", reduced.content)
        self.assertNotIn("x" * 300, reduced.content)
        self.assertLessEqual(reduced.estimated_tokens, 120)

    def test_context_assembler_builds_packet_with_working_set_and_budget(self):
        from python_langgraph.context_os import ContextAssembler

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            packet = ContextAssembler().build(
                stage="chapter_writing",
                user_message="写第一章",
                context={
                    "work_path": str(root),
                    "goal_request": {"goal_type": "write", "target_assets": ["chapter"]},
                    "goal_plan": {"steps": [{"intent": "write_chapter"}]},
                },
                model_config={"context_os": {"token_budget": 1000}},
            )
            system, user, metadata = packet.to_prompt_parts()

            self.assertIn("小说", system)
            self.assertIn("写第一章", user)
            self.assertIn("working_set", [layer.name for layer in packet.layers])
            self.assertTrue(metadata["context_os_enabled"])
            self.assertEqual(metadata["stage"], "chapter_writing")

    def test_context_assembler_injects_tool_definitions_into_system_layer(self):
        from python_langgraph.context_os import ContextAssembler

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            packet = ContextAssembler().build(
                stage="update_canon",
                user_message="补充隐藏世界观",
                context={"work_path": str(root)},
                model_config={"context_os": {"token_budget": 1000}},
            )
            system, _, metadata = packet.to_prompt_parts()

            self.assertIn("工具定义", system)
            self.assertIn("write_canon_node", system)
            self.assertIn("tool_definitions", [layer["name"] for layer in metadata["layers"]])

    def test_context_assembler_uses_stage_specific_budget(self):
        from python_langgraph.context_os import ContextAssembler

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            packet = ContextAssembler().build(
                stage="chapter_writing",
                user_message="写第一章",
                context={"work_path": str(root)},
                model_config={"context_os": {"token_budget": 1000, "stage_budgets": {"chapter_writing": 80}}},
            )

            self.assertEqual(packet.token_budget, 80)
            self.assertLessEqual(packet.estimated_tokens, 80)

    def test_contextual_llm_calls_complete_with_assembled_prompt(self):
        from python_langgraph.context_os.contextual_llm import complete_with_context

        captured = {}

        def fake_complete(**kwargs):
            captured.update(kwargs)
            return "ok"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_work(root)
            with patch("python_langgraph.context_os.contextual_llm.complete", fake_complete):
                result = complete_with_context(
                    stage="chapter_writing",
                    user_message="写第一章",
                    context={"work_path": str(root), "goal_request": {"goal_type": "write"}},
                    model_config={"provider": "fake", "model": "fake"},
                    fallback_system="旧系统",
                    fallback_user="旧用户",
                )

        self.assertEqual(result.text, "ok")
        self.assertIn("小说", captured["system"])
        self.assertIn("写第一章", captured["user"])
        self.assertIn("cache_hint", captured)
        self.assertEqual(len(captured["cache_hint"]["stable_prefix_key"]), 64)
        self.assertTrue(result.metadata["context_os_enabled"])

    def _write_work(self, root: Path) -> None:
        (root / ".novel").mkdir(parents=True, exist_ok=True)
        (root / ".novel" / "meta.json").write_text(
            json.dumps({"id": "work-test", "title": "源", "genre": "科幻"}, ensure_ascii=False),
            encoding="utf-8",
        )
        (root / "characters.json").write_text(json.dumps({"hero": {"name": "林川"}}, ensure_ascii=False), encoding="utf-8")
        (root / "worldviews.json").write_text(json.dumps({"rules": ["公开规则"]}, ensure_ascii=False), encoding="utf-8")
        (root / "timelines.json").write_text(json.dumps({"plot_timeline": []}, ensure_ascii=False), encoding="utf-8")
        (root / "outline.json").write_text(json.dumps({"items": []}, ensure_ascii=False), encoding="utf-8")
        (root / "chapters").mkdir(exist_ok=True)


if __name__ == "__main__":
    unittest.main()
