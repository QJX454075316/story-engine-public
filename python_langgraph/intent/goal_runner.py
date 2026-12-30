"""Compatibility wrapper for the Agent OS goal runner.

The canonical implementation lives in ``python_langgraph.agent_os.goal_runner``.
This module remains so older imports and tests keep working while intent-layer
code is gradually reduced to routing helpers.
"""

from ..agent_os.goal_runner import *  # noqa: F401,F403
