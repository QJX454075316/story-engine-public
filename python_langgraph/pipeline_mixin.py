"""
Pipeline method mixin for AgentOrchestrator.

OPT-03: the ~1300-line implementation was split by domain into
pipeline_<domain>_mixin.py files. This module now only aggregates them so
that self.orch._pipeline_* resolution is unchanged for the chapter_pipeline stages.
"""

from .pipeline_shared_mixin import PipelineSharedMixin
from .pipeline_character_mixin import PipelineCharacterMixin
from .pipeline_plot_mixin import PipelinePlotMixin
from .pipeline_canon_mixin import PipelineCanonMixin
from .pipeline_world_mixin import PipelineWorldMixin
from .pipeline_writing_mixin import PipelineWritingMixin
from .pipeline_postprocess_mixin import PipelinePostprocessMixin


class PipelineMethodsMixin(
    PipelineSharedMixin,
    PipelineCharacterMixin,
    PipelinePlotMixin,
    PipelineCanonMixin,
    PipelineWorldMixin,
    PipelineWritingMixin,
    PipelinePostprocessMixin,
):
    """Mixin providing _pipeline_* methods for chapter writing (aggregator)."""
    pass
