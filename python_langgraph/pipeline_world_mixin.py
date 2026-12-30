"""World-domain pipeline delegation mixin for AgentOrchestrator.

v7.8 P5b: implementation moved verbatim to
``chapter_pipeline/world_service.WorldPipelineService``.
v7.9 P3: _pipeline_recent_chapters 桩已删（服务内改为 self.）；其余 5 个保留——
chapter_pipeline 测试的 fake orchestrator 直接实现同名方法。
"""


class PipelineWorldMixin:
    """world domain _pipeline_* delegates（实现见 chapter_pipeline/world_service.py）。"""

    @property
    def _world_service(self):
        if getattr(self, "_world_service_inst", None) is None:
            from .chapter_pipeline.world_service import WorldPipelineService
            self._world_service_inst = WorldPipelineService(self)
        return self._world_service_inst

    def _pipeline_volume_context(self, *args, **kwargs):
        return self._world_service._pipeline_volume_context(*args, **kwargs)

    def _pipeline_working_memory(self, *args, **kwargs):
        return self._world_service._pipeline_working_memory(*args, **kwargs)

    def _pipeline_memory_router_context(self, *args, **kwargs):
        return self._world_service._pipeline_memory_router_context(*args, **kwargs)

    def _pipeline_volume_blueprint(self, *args, **kwargs):
        return self._world_service._pipeline_volume_blueprint(*args, **kwargs)

    def _pipeline_world_sim_context(self, *args, **kwargs):
        return self._world_service._pipeline_world_sim_context(*args, **kwargs)
