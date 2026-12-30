"""Lazy component registry for AgentOrchestrator.

v7.8 P2: the previous version exposed one @property per component on
``ComponentAccessorsMixin`` (each caching into a ``self._xxx`` slot declared
in ``AgentOrchestrator.__init__``). That meant every new component needed
edits in three places (property, slot declaration, deferred import).

Now the cached components are registered in a single factories table
(``build_component_factories``). ``AgentOrchestrator.__getattr__`` resolves
public names through it, preserving the legacy semantics exactly:

- public access (``orch.smart_loop``) builds on first use and caches into
  the same private slot (``self._smart_loop``) as before;
- pre-seeded slots win (tests inject fakes via ``orch._smart_loop = fake``,
  ``load_worldview``/``load_characters`` preload real components);
- a slot explicitly set to ``None`` is rebuilt, matching the old
  ``if self._xxx is None`` checks;
- reading an unbuilt private slot returns ``None`` instead of raising,
  matching the old ``__init__`` declarations.

The two components that must NOT be cached stay as plain properties on
``ComponentAccessorsMixin``: ``story_state`` (live state) and ``publish_hook``
(cache ownership lives in the publishing wiring registry).

The five Novel Agent 2.0 Character-Driven slots (``_behavior_manager`` etc.)
are direct-``None``-checked by orchestrator_tasks / pipeline mixins and keep
their explicit ``__init__`` declarations — intentionally not registry-managed.
"""

import os
from typing import Any, Callable, Dict, Tuple

from .world.story_state import StoryState
from .character.character import CharacterManager, CharacterMemorySystem
from .character.character_brain import CharacterBrain
from .world.world_agent import WorldAgent

# factory(orch) -> component instance
Factory = Callable[[Any], Any]


def _build_world_state_db(orch) -> Any:
    from .world.world_state_db import WorldStateDB
    user_data = os.environ.get("ELECTRON_USER_DATA")
    db_path = os.path.join(user_data, "world_state.db") if user_data else None
    return WorldStateDB(db_path)


def build_component_factories() -> Dict[str, Tuple[str, Factory]]:
    """公共组件名 -> (私有槽位名, 工厂) 的注册表。工厂体与 v7.8 前的
    property 实现逐行对应，仅把 self 换成 orch。"""
    return {
        "world_agent": ("_world_agent", lambda orch: WorldAgent()),
        "character_manager": (
            "_character_manager",
            lambda orch: CharacterManager(orch.work_id),
        ),
        "character_brain": (
            "_character_brain",
            lambda orch: CharacterBrain(
                orch._llm_fn, CharacterMemorySystem(orch.memory_system)
            ),
        ),
        "world_state_db": ("_world_state_db", _build_world_state_db),
        "character_manager_v2": (
            "_character_manager_v2",
            lambda orch: _lazy_character_manager_v2(orch),
        ),
        "memory_manager": (
            "_memory_manager",
            lambda orch: _lazy_memory_manager(orch),
        ),
        "hierarchical_planner": (
            "_hierarchical_planner",
            lambda orch: _lazy_hierarchical_planner(orch),
        ),
        "narrative_context_engine": (
            "_narrative_context_engine",
            lambda orch: _lazy_narrative_context_engine(orch),
        ),
        "token_allocator": (
            "_token_allocator",
            lambda orch: _lazy_token_allocator(),
        ),
        "scene_director": (
            "_scene_director",
            lambda orch: _lazy_scene_director(orch),
        ),
        "decision_model": (
            "_decision_model",
            lambda orch: _lazy_decision_model(orch),
        ),
        "context_compressor": (
            "_context_compressor",
            lambda orch: _lazy_context_compressor(orch),
        ),
        "style_engine": (
            "_style_engine",
            lambda orch: _lazy_style_engine(),
        ),
        "narrative_simulator": (
            "_narrative_simulator",
            lambda orch: _lazy_narrative_simulator(orch),
        ),
        "genre_plugin_registry": (
            "_genre_plugin_registry",
            lambda orch: _lazy_genre_plugin_registry(orch),
        ),
        "capability_registry": (
            "_capability_registry",
            lambda orch: _lazy_capability_registry(orch),
        ),
        "auto_learner": (
            "_auto_learner",
            lambda orch: _lazy_auto_learner(orch),
        ),
        "runtime_loop": (
            "_runtime_loop",
            lambda orch: _lazy_runtime_loop(orch),
        ),
        "goal_manager": (
            "_goal_manager",
            lambda orch: _lazy_goal_manager(orch),
        ),
        "conflict_manager": (
            "_conflict_manager",
            lambda orch: _lazy_conflict_manager(orch),
        ),
        "autonomous_scheduler": (
            "_autonomous_scheduler",
            lambda orch: _lazy_autonomous_scheduler(orch),
        ),
        "smart_loop": (
            "_smart_loop",
            lambda orch: _lazy_smart_loop(orch),
        ),
        "chapter_pipeline": (
            "_chapter_pipeline",
            lambda orch: _lazy_chapter_pipeline(orch),
        ),
    }


# ---------------------------------------------------------------------------
# Deferred-import factories（保持与原 property 相同的延迟导入，避免 import cycle）
# ---------------------------------------------------------------------------

def _lazy_character_manager_v2(orch):
    from .character.character_manager_v2 import CharacterManagerV2
    return CharacterManagerV2(db=orch.world_state_db)


def _lazy_memory_manager(orch):
    from .character.character_memory_expanded import CharacterMemoryManager
    return CharacterMemoryManager(
        work_id=orch.work_id,
        db=orch.world_state_db,
        chroma_memory=orch.memory_system,
        llm_fn=orch._llm_fn,
    )


def _lazy_hierarchical_planner(orch):
    from .world.plot_planner import HierarchicalPlanner
    return HierarchicalPlanner(
        db=orch.world_state_db,
        model_config=orch.model_config,
    )


def _lazy_narrative_context_engine(orch):
    from .memory.narrative_context_engine import NarrativeContextEngine
    from .memory.context_scorer import ContextScorer
    from .memory.dynamic_token_allocator import DynamicTokenAllocator
    return NarrativeContextEngine(
        db=orch.world_state_db,
        memory_mgr=orch.memory_manager,
        planner=orch.hierarchical_planner,
        llm_fn=orch._llm_fn,
        context_compressor=orch.context_compressor,
        # v5 Context OS: wire ContextScorer (same-tier secondary sort)
        # and DynamicTokenAllocator (per-category budget). Both optional;
        # engine falls back to legacy single-pool logic if removed.
        context_scorer=ContextScorer(),
        token_allocator=DynamicTokenAllocator(total=8000),
    )


def _lazy_token_allocator():
    from .memory.dynamic_token_allocator import DynamicTokenAllocator
    return DynamicTokenAllocator(total=8000)


def _lazy_scene_director(orch):
    from .writing.scene_director import SceneDirector
    return SceneDirector(
        llm_fn=orch._llm_fn,
        async_llm_fn=orch._stage_async_llm_fn("planner"),
    )


def _lazy_decision_model(orch):
    from .character.decision_model import DecisionModel
    return DecisionModel(
        llm_fn=orch._llm_fn,
        async_llm_fn=orch._stage_async_llm_fn("planner"),
    )


def _lazy_context_compressor(orch):
    from .memory.context_compressor import ContextCompressor
    return ContextCompressor(
        db=orch.world_state_db,
        llm_fn=orch._llm_fn,
    )


def _lazy_style_engine():
    from .writing.style_engine import StyleEngine
    return StyleEngine()


def _lazy_narrative_simulator(orch):
    from .writing.narrative_simulator import NarrativeSimulator
    return NarrativeSimulator(llm_fn=orch._llm_fn)


def _lazy_genre_plugin_registry(orch):
    from .genre_plugin import GenrePluginRegistry
    registry = GenrePluginRegistry()
    registry.auto_register_builtins()
    try:
        from .genre_packs import load_genre_packs
        load_genre_packs(registry)
    except Exception as e:
        from .core.logger import get_logger
        get_logger(__name__).error(f"load_genre_packs failed (non-fatal): {e}")
    return registry


def _lazy_capability_registry(orch):
    from .capability_registry import CapabilityRegistry, create_builtin_capabilities
    registry = CapabilityRegistry()
    for cap in create_builtin_capabilities(orch):
        registry.register(cap)
    return registry


def _lazy_auto_learner(orch):
    from .learning.auto_learning import AutoLearner
    storage = os.environ.get("ELECTRON_USER_DATA", os.path.join(os.path.dirname(__file__), ".."))
    return AutoLearner(storage)


def _lazy_runtime_loop(orch):
    from .task.runtime_loop import NarrativeRuntimeLoop
    return NarrativeRuntimeLoop(
        work_id=orch.work_id,
        model_config=orch.model_config,
        db=orch.world_state_db,
        memory_mgr=orch.memory_manager,
        planner=orch.hierarchical_planner,
        context_engine=orch.narrative_context_engine,
        writer_agent=orch.writer_agent,
        llm_fn=orch._llm_fn,
    )


def _lazy_goal_manager(orch):
    from .character.character_goals import GoalManager
    return GoalManager(
        db=orch.world_state_db,
        llm_fn=orch._llm_fn,
    )


def _lazy_conflict_manager(orch):
    from .conflict_engine import ConflictManager
    return ConflictManager(
        db=orch.world_state_db,
        goal_manager=orch.goal_manager,
        llm_fn=orch._llm_fn,
    )


def _lazy_autonomous_scheduler(orch):
    from .autonomous_scheduler import AutonomousScheduler
    return AutonomousScheduler(orchestrator=orch, db=orch.world_state_db)


def _lazy_smart_loop(orch):
    from .task.smart_loop import SmartLoop
    return SmartLoop(orchestrator=orch)


def _lazy_chapter_pipeline(orch):
    from .chapter_pipeline import ChapterPipelineExecutor
    return ChapterPipelineExecutor(orch)


class ComponentAccessorsMixin:
    """仅保留"不可缓存"的组件访问（缓存语义不属于 orchestrator 的组件）。"""

    @property
    def story_state(self) -> StoryState:
        """获取故事状态（实时视图，禁止缓存）"""
        return self.story_state_store.get_state()

    @property
    def publish_hook(self):
        """External publishing is intentionally disabled in the public edition."""
        return None
