"""Postprocess-domain pipeline delegation mixin for AgentOrchestrator.

v7.8 P5b: implementation moved verbatim to
``chapter_pipeline/postprocess_service.PostprocessPipelineService``.
移除某个委托前，先把调用点迁到 ``orch._postprocess_service.<name>``。
"""


class PipelinePostprocessMixin:
    """postprocess domain _pipeline_* delegates（实现见 chapter_pipeline/postprocess_service.py）。"""

    @property
    def _postprocess_service(self):
        if getattr(self, "_postprocess_service_inst", None) is None:
            from .chapter_pipeline.postprocess_service import PostprocessPipelineService
            self._postprocess_service_inst = PostprocessPipelineService(self)
        return self._postprocess_service_inst

    def _pipeline_extract_events(self, *args, **kwargs):
        return self._postprocess_service._pipeline_extract_events(*args, **kwargs)

    async def _pipeline_extract_events_async(self, *args, **kwargs):
        return await self._postprocess_service._pipeline_extract_events_async(*args, **kwargs)

    def _pipeline_update_facts(self, *args, **kwargs):
        return self._postprocess_service._pipeline_update_facts(*args, **kwargs)

    async def _pipeline_update_facts_async(self, *args, **kwargs):
        return await self._postprocess_service._pipeline_update_facts_async(*args, **kwargs)

    def _pipeline_critic_eval(self, *args, **kwargs):
        return self._postprocess_service._pipeline_critic_eval(*args, **kwargs)

    async def _pipeline_critic_eval_async(self, *args, **kwargs):
        return await self._postprocess_service._pipeline_critic_eval_async(*args, **kwargs)

    def _pipeline_narrative_check_post(self, *args, **kwargs):
        return self._postprocess_service._pipeline_narrative_check_post(*args, **kwargs)

    def _pipeline_analytics_post(self, *args, **kwargs):
        return self._postprocess_service._pipeline_analytics_post(*args, **kwargs)
