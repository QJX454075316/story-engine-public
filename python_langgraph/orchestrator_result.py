"""Shared result dataclass for the orchestrator and its extracted mixins.

Lives in its own module so both `orchestrator.py` and the extracted
`orchestrator_tasks.py` mixin can import it without a circular dependency.
"""

from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class OrchestratorResult:
    """调度器执行结果"""
    success: bool
    intent: str = ""
    output: Dict[str, Any] = field(default_factory=dict)
    error: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
