"""Task-generation delegation mixin for AgentOrchestrator.

v7.8 P4: the implementation (task handlers, post-chapter updates,
generation/decision API, canon helpers — ~950 lines) moved verbatim to
``task/generation_service.GenerationService``.

v7.9 P3: delegation stubs with no external dependency were removed.
``capability_registry.create_builtin_capabilities`` now binds
``orchestrator._generation_service._task_*`` directly, service-internal
callbacks go through ``self.<name>`` instead of ``self.orch.<name>``, and the
remaining cross-service callers use ``orch._generation_service.<name>``.

Every stub still here is kept for a stated reason (see per-method comments):
tests call it on the orchestrator, callers probe it with ``getattr(orch, ...)``,
or it is part of the orchestrator's public generation API.
"""


class TaskGenerationMixin:
    @property
    def _generation_service(self):
        if getattr(self, "_generation_service_inst", None) is None:
            from .task.generation_service import GenerationService
            self._generation_service_inst = GenerationService(self)
        return self._generation_service_inst

    # ===== capability handlers =====

    async def _task_update_canon(self, user_input, context):
        # 保留：tests/test_prompt_source_brief.py 直接调用 orch._task_update_canon
        return await self._generation_service._task_update_canon(user_input, context)

    # ===== Character-Driven helpers =====

    def _get_world_db(self):
        # 保留：chapter_pipeline/* 与 task/smart_loop_outline 以 getattr(orch, "_get_world_db") 探测
        return self._generation_service._get_world_db()

    def _extract_character_names(self, context):
        # 保留：tests/test_character_tier_roster.py 在 orchestrator 上直接调用
        return self._generation_service._extract_character_names(context)

    def _get_characters_from_context(self, context):
        # 保留：tests/test_character_tier_roster.py 在 orchestrator 上直接调用
        return self._generation_service._get_characters_from_context(context)

    # ===== 记忆 =====

    def retrieve_memory_context(self, query):
        # 保留：chapter_pipeline/preparation.py 经 self.orch 调用，且
        # tests/test_chapter_pipeline_{integration,modes}.py 的 fake orchestrator 直接实现此名
        return self._generation_service.retrieve_memory_context(query)

    # ===== 生成 / 决策 API（orchestrator 公开面，保留）=====

    async def check_world_constraints(self, plot_decision, character_decisions, context):
        return await self._generation_service.check_world_constraints(plot_decision, character_decisions, context)

    async def generate_plot(self, user_input, context):
        return await self._generation_service.generate_plot(user_input, context)

    async def generate_roles(self, user_input, context):
        return await self._generation_service.generate_roles(user_input, context)

    async def modify_roles(self, user_input, context):
        return await self._generation_service.modify_roles(user_input, context)

    async def generate_worldview(self, user_input, context):
        return await self._generation_service.generate_worldview(user_input, context)

    async def generate_timeline(self, user_input, context):
        return await self._generation_service.generate_timeline(user_input, context)

    async def generate_outline(self, user_input, context):
        return await self._generation_service.generate_outline(user_input, context)

    async def split_outline(self, user_input, context):
        return await self._generation_service.split_outline(user_input, context)

    async def rewrite_text(self, user_input, context):
        return await self._generation_service.rewrite_text(user_input, context)

    async def summarize_chapter(self, user_input, context):
        return await self._generation_service.summarize_chapter(user_input, context)

    async def check_consistency(self, user_input, context):
        return await self._generation_service.check_consistency(user_input, context)

    # ===== source brief =====

    def _attach_source_brief(self, context, user_input, intents):
        # 不依赖实例状态；tests/test_prompt_source_brief.py 以未绑定方式 +
        # object() 假 self 调用，因此这里不走 self._generation_service。
        from .task.generation_service import GenerationService
        return GenerationService._attach_source_brief(context, user_input, intents)
