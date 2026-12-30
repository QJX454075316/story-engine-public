"""Explicit execution modes for orchestrator turns."""

from enum import Enum


class ExecutionMode(str, Enum):
    GOAL_RUNNER = "goal_runner"
    SMART_LOOP = "smart_loop"
    SINGLE_INTENT = "single_intent"
    QUERY = "query"
    MANAGEMENT = "management"
    LEGACY_WORKFLOW = "legacy_workflow"
