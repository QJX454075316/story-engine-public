"""Plot-domain pipeline delegation mixin for AgentOrchestrator.

v7.8 P5b: implementation moved verbatim to
``chapter_pipeline/plot_service.PlotPipelineService``.
v7.9 P3: _pipeline_pacing_check / _pipeline_tension_check 零引用已删；其余 9 个保留——
chapter_pipeline 测试的 fake orchestrator 直接实现同名方法。
"""


class PipelinePlotMixin:
    """plot domain _pipeline_* delegates（实现见 chapter_pipeline/plot_service.py）。"""

    @property
    def _plot_service(self):
        if getattr(self, "_plot_service_inst", None) is None:
            from .chapter_pipeline.plot_service import PlotPipelineService
            self._plot_service_inst = PlotPipelineService(self)
        return self._plot_service_inst

    def _pipeline_drama_guidance(self, *args, **kwargs):
        return self._plot_service._pipeline_drama_guidance(*args, **kwargs)

    def _pipeline_get_arc_progress(self, *args, **kwargs):
        return self._plot_service._pipeline_get_arc_progress(*args, **kwargs)

    def _pipeline_suspense_check(self, *args, **kwargs):
        return self._plot_service._pipeline_suspense_check(*args, **kwargs)

    def _pipeline_plot_arc_check(self, *args, **kwargs):
        return self._plot_service._pipeline_plot_arc_check(*args, **kwargs)

    def _pipeline_conflict_context(self, *args, **kwargs):
        return self._plot_service._pipeline_conflict_context(*args, **kwargs)

    def _pipeline_foreshadow_check(self, *args, **kwargs):
        return self._plot_service._pipeline_foreshadow_check(*args, **kwargs)

    def _pipeline_chapter_goal(self, *args, **kwargs):
        return self._plot_service._pipeline_chapter_goal(*args, **kwargs)

    def _pipeline_story_graph(self, *args, **kwargs):
        return self._plot_service._pipeline_story_graph(*args, **kwargs)

    def _pipeline_update_arcs(self, *args, **kwargs):
        return self._plot_service._pipeline_update_arcs(*args, **kwargs)
