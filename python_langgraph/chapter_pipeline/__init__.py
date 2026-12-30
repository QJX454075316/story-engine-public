"""Chapter writing pipeline package.

This package keeps AgentOrchestrator focused on routing and task dispatch,
while chapter generation is split into preparation, planning, context,
writing, and post-processing stages.
"""

from .executor import ChapterPipelineExecutor
from .models import (
    ChapterPipelineContext,
    ChapterPreparationResult,
    ChapterPlanningResult,
    ChapterContextResult,
    ChapterWritingResult,
    ChapterPostProcessResult,
    PipelineIssue,
    PipelineStageMetric,
)

__all__ = [
    "ChapterPipelineExecutor",
    "ChapterPipelineContext",
    "ChapterPreparationResult",
    "ChapterPlanningResult",
    "ChapterContextResult",
    "ChapterWritingResult",
    "ChapterPostProcessResult",
    "PipelineIssue",
    "PipelineStageMetric",
]
