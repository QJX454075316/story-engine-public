#!/usr/bin/env python3
"""Tests for the narrative runtime loop."""

import unittest

from python_langgraph.task.runtime_loop import ActionPlan, NarrativeRuntimeLoop, Observation


class _FakeDB:
    def __init__(self):
        self.recorded = None

    def get_chapter_count(self, work_id):
        return 2

    def upsert_chapter_record(self, **kwargs):
        self.recorded = kwargs
        return "chapter-record"

    def get_work(self, work_id):
        return {"genre": "科幻"}


class _FakeWriter:
    async def write(self, **kwargs):
        return {
            "content": "正文内容" * 80,
            "summary": "本章摘要",
        }


class NarrativeRuntimeLoopTest(unittest.IsolatedAsyncioTestCase):
    async def test_act_records_observed_tension(self):
        db = _FakeDB()
        loop = NarrativeRuntimeLoop(
            work_id="work-1",
            model_config={},
            db=db,
            memory_mgr=None,
            planner=None,
            context_engine=None,
            writer_agent=_FakeWriter(),
        )
        loop._last_observation = Observation(
            work_id="work-1",
            world_summary="{}",
            character_states=[],
            active_plot_arcs=[],
            pending_events=[],
            recent_chapters=[],
            current_tension=90,
            chapter_count=2,
        )

        result = await loop.act(ActionPlan(
            action_type="write_chapter",
            description="写下一章",
            expected_tension_change=20,
        ))

        self.assertTrue(result.success)
        self.assertEqual(db.recorded["tension_before"], 90)
        self.assertEqual(db.recorded["tension_after"], 100)


if __name__ == "__main__":
    unittest.main()
