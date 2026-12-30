"""Character-domain pipeline delegation mixin for AgentOrchestrator.

v7.8 P5b: implementation moved verbatim to
``chapter_pipeline/character_service.CharacterPipelineService``.

注意：``_task_write_chapter`` 是 capability_registry 绑定的 handler，
dag_engine._invoke_capability_handler 会 ``inspect.signature`` 内省并按参数名
注入 user_input/context/previous_results——委托必须保持显式签名，不能用
*args/**kwargs。
移除某个委托前，先把调用点迁到 ``orch._character_service.<name>``。
"""

from typing import Any, Dict


class PipelineCharacterMixin:
    """character domain _pipeline_* delegates（实现见 chapter_pipeline/character_service.py）。"""

    @property
    def _character_service(self):
        if getattr(self, "_character_service_inst", None) is None:
            from .chapter_pipeline.character_service import CharacterPipelineService
            self._character_service_inst = CharacterPipelineService(self)
        return self._character_service_inst

    def _pipeline_extract_previous_results(self, *args, **kwargs):
        return self._character_service._pipeline_extract_previous_results(*args, **kwargs)

    def _pipeline_extract_chapter_info(self, *args, **kwargs):
        return self._character_service._pipeline_extract_chapter_info(*args, **kwargs)

    def _pipeline_prep_characters(self, *args, **kwargs):
        return self._character_service._pipeline_prep_characters(*args, **kwargs)

    def _pipeline_decide_characters(self, *args, **kwargs):
        return self._character_service._pipeline_decide_characters(*args, **kwargs)

    async def _pipeline_decide_characters_async(self, *args, **kwargs):
        return await self._character_service._pipeline_decide_characters_async(*args, **kwargs)

    @staticmethod
    def _pipeline_character_profiles(character_names: list, states: dict) -> list:
        from .chapter_pipeline.character_service import CharacterPipelineService
        return CharacterPipelineService._pipeline_character_profiles(character_names, states)

    def _pipeline_character_long_arc_post(self, *args, **kwargs):
        return self._character_service._pipeline_character_long_arc_post(*args, **kwargs)

    async def _task_write_chapter(self, user_input: str, context: Dict[str, Any],
                                  previous_results: Dict[str, Any]) -> Dict[str, Any]:
        # capability handler：签名被 dag_engine 内省，必须显式（见模块 docstring）。
        return await self._character_service._task_write_chapter(user_input, context, previous_results)
