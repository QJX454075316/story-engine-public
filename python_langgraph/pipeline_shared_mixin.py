"""Shared-domain pipeline delegation mixin for AgentOrchestrator.

v7.8 P5b: implementation moved verbatim to
``chapter_pipeline/shared_service.SharedPipelineService``. Same-name delegates
kept for chapter_pipeline stages / pipeline mixins calling
``self.orch._pipeline_*`` (and ``self.orch._save_engine_artifact`` etc.).

v7.9 P3: 5 个无外部依赖的桩已删；其余 6 个保留——chapter_pipeline 阶段经 self.orch 调用且
多个测试的 fake orchestrator 直接实现同名方法（如 _save_engine_artifact）。
"""


class PipelineSharedMixin:
    """shared domain _pipeline_* delegates（实现见 chapter_pipeline/shared_service.py）。"""

    @property
    def _shared_service(self):
        if getattr(self, "_shared_service_inst", None) is None:
            from .chapter_pipeline.shared_service import SharedPipelineService
            self._shared_service_inst = SharedPipelineService(self)
        return self._shared_service_inst

    def _save_engine_artifact(self, *args, **kwargs):
        return self._shared_service._save_engine_artifact(*args, **kwargs)

    def _begin_engine_artifact_buffer(self, *args, **kwargs):
        return self._shared_service._begin_engine_artifact_buffer(*args, **kwargs)

    def _end_engine_artifact_buffer(self, *args, **kwargs):
        return self._shared_service._end_engine_artifact_buffer(*args, **kwargs)

    def _flush_engine_artifacts(self, *args, **kwargs):
        return self._shared_service._flush_engine_artifacts(*args, **kwargs)

    def _to_jsonable(self, *args, **kwargs):
        return self._shared_service._to_jsonable(*args, **kwargs)

    @staticmethod
    def _outline_guard_chapter_no(context) -> int:
        from .chapter_pipeline.shared_service import SharedPipelineService
        return SharedPipelineService._outline_guard_chapter_no(context)

    def _format_roles_for_writer(self, *args, **kwargs):
        return self._shared_service._format_roles_for_writer(*args, **kwargs)
