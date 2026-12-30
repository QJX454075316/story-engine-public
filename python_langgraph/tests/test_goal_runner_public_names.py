"""Lock the public surface of ``agent_os.goal_runner`` and its compat shim.

v7.9 P1 splits ``GoalRunner.run()`` and moves ``GoalPlanner`` into its own
module. Both ``python_langgraph.agent_os.goal_runner`` and the backward-compat
``python_langgraph.intent.goal_runner`` (``import *``) must keep exposing the
same public names, bound to the same objects.
"""

import unittest

EXPECTED_PUBLIC_NAMES = frozenset({
    "GOAL_RUN_SCHEMA_VERSION",
    "ConversationMemory",
    "GoalPlan",
    "GoalPlanner",
    "GoalRunner",
    "GoalStep",
    "build_goal_plan_preview",
    "goal_checkpoint_path",
    "list_goal_checkpoints",
    "load_goal_checkpoint",
    "save_goal_checkpoint",
})


class GoalRunnerPublicNamesTests(unittest.TestCase):
    def test_agent_os_goal_runner_public_names_are_stable(self):
        from python_langgraph.agent_os import goal_runner

        self.assertEqual(frozenset(goal_runner.__all__), EXPECTED_PUBLIC_NAMES)
        for name in EXPECTED_PUBLIC_NAMES:
            self.assertTrue(hasattr(goal_runner, name), name)

    def test_intent_goal_runner_compat_layer_reexports_same_objects(self):
        from python_langgraph.agent_os import goal_runner as canonical
        from python_langgraph.intent import goal_runner as compat

        for name in EXPECTED_PUBLIC_NAMES:
            self.assertTrue(hasattr(compat, name), name)
            self.assertIs(getattr(compat, name), getattr(canonical, name), name)


if __name__ == "__main__":
    unittest.main()
