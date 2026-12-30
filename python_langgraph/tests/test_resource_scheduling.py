#!/usr/bin/env python3
"""v7.4 P4: resource-aware SmartLoop scheduling coverage."""

import unittest

from python_langgraph.task.smart_loop import SmartLoop
from python_langgraph.task.smart_loop_types import LoopTask
from python_langgraph.task.task_resources import (
    ResourceProfile,
    resources_for_intent,
    task_profile,
)


class ResourceProfileTest(unittest.TestCase):
    def test_unknown_intent_is_not_parallel_safe(self):
        prof = resources_for_intent("totally_unknown_intent")
        self.assertFalse(prof.known)
        self.assertTrue(prof.conflicts_with(resources_for_intent("generate_roles")))

    def test_disjoint_writers_do_not_conflict(self):
        roles = resources_for_intent("generate_roles")
        worldview = resources_for_intent("generate_worldview")
        self.assertFalse(roles.conflicts_with(worldview))
        self.assertEqual(roles.conflict_reason(worldview), "independent")

    def test_same_writer_conflicts(self):
        a = resources_for_intent("generate_worldview")
        b = resources_for_intent("generate_timeview")  # also writes worldviews
        self.assertTrue(a.conflicts_with(b))
        self.assertTrue(a.conflict_reason(b).startswith("write_write:"))

    def test_read_write_overlap_conflicts(self):
        # outline reads characters; roles writes characters -> conflict
        outline = resources_for_intent("generate_outline")
        roles = resources_for_intent("generate_roles")
        self.assertTrue(outline.conflicts_with(roles))

    def test_check_consistency_parallel_with_update_memory(self):
        check = resources_for_intent("check_consistency")
        mem = resources_for_intent("update_memory")
        self.assertFalse(check.conflicts_with(mem))

    def test_write_chapter_not_parallel_safe(self):
        a = resources_for_intent("write_chapter")
        self.assertFalse(a.parallel_safe)
        self.assertTrue(a.conflicts_with(resources_for_intent("generate_roles")))

    def test_task_level_override_takes_precedence(self):
        task = LoopTask(
            id="t1", intent="unknown", description="x",
            reads=["workspace:a"], writes=["workspace:b"], parallel_safe=True,
        )
        prof = task_profile(task)
        self.assertTrue(prof.known)
        self.assertIn("workspace:b", prof.writes)


class ResourceBatcherTest(unittest.TestCase):
    def _batches(self, tasks):
        loop = SmartLoop()
        return [[t.intent for t in b] for b in loop._group_parallel_batches(tasks)]

    def test_check_and_memory_stay_in_one_batch(self):
        batches = self._batches([
            LoopTask(id="check", intent="check_consistency", description="检查"),
            LoopTask(id="memory", intent="update_memory", description="记忆"),
        ])
        self.assertEqual(batches, [["check_consistency", "update_memory"]])

    def test_disjoint_generators_batch_together(self):
        batches = self._batches([
            LoopTask(id="w", intent="generate_worldview", description="世界观"),
            LoopTask(id="r", intent="generate_roles", description="角色"),
        ])
        self.assertEqual(batches, [["generate_worldview", "generate_roles"]])

    def test_conflicting_writers_split(self):
        batches = self._batches([
            LoopTask(id="w1", intent="generate_worldview", description="世界观"),
            LoopTask(id="w2", intent="generate_timeview", description="世界观视图"),
        ])
        self.assertEqual(batches, [["generate_worldview"], ["generate_timeview"]])

    def test_unknown_intent_serialized(self):
        batches = self._batches([
            LoopTask(id="a", intent="generate_roles", description="角色"),
            LoopTask(id="b", intent="mystery_intent", description="未知"),
        ])
        self.assertEqual(batches, [["generate_roles"], ["mystery_intent"]])

    def test_dependency_forces_new_batch(self):
        batches = self._batches([
            LoopTask(id="w", intent="generate_worldview", description="世界观"),
            LoopTask(
                id="r", intent="generate_roles", description="角色",
                dependencies=["generate_worldview"],
            ),
        ])
        self.assertEqual(batches, [["generate_worldview"], ["generate_roles"]])

    def test_write_chapters_never_parallel(self):
        batches = self._batches([
            LoopTask(id="c1", intent="write_chapter", description="第一章"),
            LoopTask(id="c2", intent="write_chapter", description="第二章"),
        ])
        self.assertEqual(batches, [["write_chapter"], ["write_chapter"]])


if __name__ == "__main__":
    unittest.main()
