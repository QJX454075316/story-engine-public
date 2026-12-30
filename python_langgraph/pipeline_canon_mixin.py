"""Canon-domain pipeline delegation mixin for AgentOrchestrator.

v7.8 P5b: implementation moved verbatim to
``chapter_pipeline/canon_service.CanonPipelineService``.
v7.9 P3: 4 个仅服务内部回调的桩已删（服务内改为 self.<name>）；其余 4 个保留——
test_chapter_pipeline_{modes}.py / test_opt_v65_optimizations.py 的 fake orchestrator 直接实现同名方法。
"""


class PipelineCanonMixin:
    """canon domain _pipeline_* delegates（实现见 chapter_pipeline/canon_service.py）。"""

    @property
    def _canon_service(self):
        if getattr(self, "_canon_service_inst", None) is None:
            from .chapter_pipeline.canon_service import CanonPipelineService
            self._canon_service_inst = CanonPipelineService(self)
        return self._canon_service_inst

    def _pipeline_canon_bundle(self, *args, **kwargs):
        return self._canon_service._pipeline_canon_bundle(*args, **kwargs)

    def _pipeline_canon_context(self, *args, **kwargs):
        return self._canon_service._pipeline_canon_context(*args, **kwargs)

    def _pipeline_canon_health(self, *args, **kwargs):
        return self._canon_service._pipeline_canon_health(*args, **kwargs)

    def _pipeline_canon_postprocess(self, *args, **kwargs):
        return self._canon_service._pipeline_canon_postprocess(*args, **kwargs)

