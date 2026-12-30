"""Task handlers, post-chapter updates, generation/decision API, and canon
helpers（v7.8 P4：从 TaskGenerationMixin 迁出的生成服务）。

约定：
- 持有 orchestrator 引用；所有跨方法/组件访问一律经 self.orch.*（包括
  调用本服务的其他方法也走 orch 委托桩），与迁移前 "patch orch 上的同名
  方法即可拦截" 的可测试性语义完全一致。
- capability_registry.create_builtin_capabilities 绑定的是 orchestrator 上
  的 _task_* 委托桩（见 orchestrator_tasks.py），不经由此类。
"""

from ..character.character import Character
from ..character.character import DynamicState
from ..character.character_behavior import BehaviorManager
from ..character.character_brain import CharacterBrain
from ..character.event_extractor import EventExtractor
from ..character.relationship_matrix import RelationshipManager
from ..character.unified_character_state import StateManager
from ..core.llm import complete
from ..core.storage import load_facts
from .. import numeric_drift
from ..state_updater import StateUpdaterFactory
from ..timeline_validator import ValidationResult
from ..world.context_builder import CharacterDecision
from ..world.context_builder import WorldConstraints
from ..world.plot_engine import PlotAgent
from ..world.plot_engine import PlotDecision
from ..world.plot_engine import generate_plot_from_template
from ..world.plot_engine import get_suitable_conflict_types
from ..world.story_state import StoryState
from ..writing.writer_agent import ChapterOutput
from ..orchestrator_result import OrchestratorResult
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
import json
import re
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("orchestrator")


class GenerationService:
    """V1 任务生成服务（原 TaskGenerationMixin 实现）。"""

    def __init__(self, orch: Any):
        self.orch = orch

    async def _task_decide_plot(self, context: Dict[str, Any], previous_results: Dict[str, Any]) -> Dict[str, Any]:
        """任务：决定剧情走向"""
        state = self.orch.story_state
        decision = await self.orch.plot_agent.decide_next(state, context)
        return {"success": True, "output": decision.to_dict()}

    async def _task_decide_characters(self, context: Dict[str, Any], previous_results: Dict[str, Any]) -> Dict[str, Any]:
        """任务：决定角色行为"""
        # 从之前结果获取剧情决策
        plot_decision = None
        for result in previous_results.values():
            if isinstance(result, dict) and result.get("output", {}).get("plot_id"):
                plot_decision = PlotDecision(**result["output"])
                break

        state = self.orch.story_state
        decisions = await self.decide_character_actions(plot_decision or PlotDecision(
            plot_id="default", title="默认", description=""), state, context)
        return {"success": True, "output": {"decisions": [d.__dict__ for d in decisions]}}

    async def _task_check_world_constraints(self, context: Dict[str, Any], previous_results: Dict[str, Any]) -> Dict[str, Any]:
        """任务：检查世界约束"""
        constraints = await self.orch.check_world_constraints(
            PlotDecision(plot_id="default", title="", description=""), [], context)
        return {"success": True, "output": constraints.to_dict() if constraints else {}}

    async def _task_validate_timeline(self, context: Dict[str, Any], previous_results: Dict[str, Any]) -> Dict[str, Any]:
        """任务：验证时间线"""
        result = self._validate_timeline_for_chapter(context)
        return {"success": result.valid, "output": result.to_dict()}

    # ================================================================
    # Novel Agent 2.0 — Character-Driven helpers
    # ================================================================

    def _init_character_driven_components(self) -> None:
        """Lazy-init Novel Agent 2.0 character-driven components."""
        if self.orch._behavior_manager is None:
            self.orch._behavior_manager = BehaviorManager(self.orch._get_world_db())
        if self.orch._state_manager is None:
            self.orch._state_manager = StateManager(self.orch._get_world_db())
        if self.orch._relationship_manager is None:
            self.orch._relationship_manager = RelationshipManager(self.orch._get_world_db())
        if self.orch._event_extractor is None:
            def llm_fn(prompt: str) -> str:
                return complete(
                    system="你是一个小说事件提取器。只返回JSON格式的结果。",
                    user=prompt,
                    provider=self.orch.model_config.get("provider", "openai_compatible"),
                    api_key=self.orch.model_config.get("api_key", ""),
                    base_url=self.orch.model_config.get("base_url", ""),
                    model=self.orch.model_config.get("model", "gpt-4o-mini"),
                    proxy=self.orch.model_config.get("proxy", ""),
                    timeout=int(self.orch.model_config.get("timeout", 60) or 60),
                )
            self.orch._event_extractor = EventExtractor(
                llm_fn,
                async_llm_fn=getattr(self.orch, "_simple_async_llm", None),
            )
        if self.orch._state_updater_factory is None:
            self.orch._state_updater_factory = StateUpdaterFactory(
                self.orch.work_id, self.orch._get_world_db(),
                self.orch._behavior_manager, self.orch._relationship_manager
            )

    def _get_world_db(self):
        """Get WorldStateDB instance (lazy)."""
        if self.orch._world_state_db is None:
            from ..world.world_state_db import get_world_state_db
            self.orch._world_state_db = get_world_state_db()
        return self.orch._world_state_db

    def _extract_character_names(self, context: Dict[str, Any]) -> List[str]:
        """Extract character names from context roles."""
        import json as _json
        names = []
        roles_text = context.get("roles", "")
        if not roles_text:
            return names
        try:
            roles_data = _json.loads(str(roles_text))
            if isinstance(roles_data, dict):
                for char_id, char_info in roles_data.items():
                    if isinstance(char_info, dict):
                        name = char_info.get("name", "")
                        if name:
                            names.append(name)
        except Exception:
            for line in str(roles_text).split("\n"):
                stripped = line.strip()
                if stripped.startswith("- ") or stripped.startswith("【"):
                    continue
        return names

    def _get_characters_from_context(self, context: Dict[str, Any]) -> list:
        """Get Character objects from context roles."""
        import json as _json
        characters = []
        roles_text = context.get("roles", "")
        if not roles_text:
            return characters
        try:
            roles_data = _json.loads(str(roles_text))
            if isinstance(roles_data, dict):
                for char_id, char_info in roles_data.items():
                    if isinstance(char_info, dict):
                        from ..character.tier import is_minor
                        if is_minor(char_info):
                            continue
                        from ..character.character import Character, StaticSetting, DynamicState, RelationshipNetwork
                        s = StaticSetting(
                            name=char_info.get("name", ""),
                            identity=char_info.get("identity", ""),
                            personality=char_info.get("personality", ""),
                            goals=char_info.get("goals", ""),
                            speech_style=char_info.get("speech_style", ""),
                            flaws=char_info.get("flaws", ""),
                            background=char_info.get("background", ""),
                        )
                        characters.append(Character(
                            id=char_id, static=s, work_id=self.orch.work_id,
                            tier=char_info.get("tier", "E"),
                            appearance_count=char_info.get("appearance_count", 0),
                            first_appearance_chapter=char_info.get("first_appearance_chapter", 0),
                            last_appearance_chapter=char_info.get("last_appearance_chapter", 0),
                            status=char_info.get("status", "active"),
                            role_type=char_info.get("role_type", "npc"),
                            importance_score=char_info.get("importance_score", 0.0),
                            reusable=char_info.get("reusable", True),
                        ))
        except Exception:
            pass
        return characters

    async def _task_check_consistency(self, context: Dict[str, Any], previous_results: Dict[str, Any]) -> Dict[str, Any]:
        """任务：一致性检查"""
        # 从之前结果获取章节内容
        chapter_content = ""
        for result in previous_results.values():
            if not isinstance(result, dict):
                continue
            output = result.get("output", {})
            if output.get("content"):
                chapter_content = output["content"]
                break

        if not chapter_content:
            return {"success": True, "output": {"score": 100, "issues": []}}

        # 事实账本：优先用 context 里已经带上的，否则按 work_path 现读一份。
        # 读不到就是空 dict，数字对账自动降级为空操作——不会因为缺账本报假警。
        facts = context.get("facts")
        if not isinstance(facts, dict) or not facts:
            facts = load_facts(context.get("work_path", ""))

        agent_context: Dict[str, Any] = {
            "roles": context.get("roles", ""),
            "worldview": context.get("worldview", ""),
            "timeline": context.get("timeline", ""),
        }
        if facts:
            agent_context["facts"] = facts
        chapter_order = context.get("chapter_order") or context.get("order")
        if chapter_order:
            agent_context["chapter_order"] = chapter_order

        report = await self.orch.consistency_agent.check(chapter_content, context=agent_context)

        return {
            "success": True,
            "output": {
                "score": report.score,
                "issues": [i.to_dict() for i in report.issues[:3]],
                "facts_checked": bool(facts),
            }
        }

    async def _task_update_memory(self, context: Dict[str, Any], previous_results: Dict[str, Any]) -> Dict[str, Any]:
        """任务：更新记忆"""
        # 从之前结果获取章节内容
        for result in previous_results.values():
            if not isinstance(result, dict):
                continue
            output = result.get("output", {})
            if output.get("content"):
                self._update_memory_after_chapter(
                    ChapterOutput(
                        title="",
                        content=output["content"],
                        summary=output.get("summary", ""),
                        word_count=output.get("word_count", 0),
                    ),
                    context
                )
                return {"success": True, "output": {}}
        return {"success": True, "output": {}}

    async def _task_update_state(self, context: Dict[str, Any], previous_results: Dict[str, Any]) -> Dict[str, Any]:
        """任务：更新状态"""
        # 从之前结果获取章节信息
        for result in previous_results.values():
            if not isinstance(result, dict):
                continue
            output = result.get("output", {})
            if output.get("content"):
                self.orch.story_state_store.after_chapter_written(
                    chapter_id=context.get("chapter_id", ""),
                    chapter_summary=output.get("summary", ""),
                    tension_change=output.get("tension_change", 0),
                )
                return {"success": True, "output": {}}
        return {"success": True, "output": {}}

    async def _task_generate_roles(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：生成角色"""
        result = await self.orch.generate_roles(user_input, context)
        return {"success": result.success, "output": result.output, "error": result.error, "metadata": result.metadata}

    async def _task_modify_roles(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：修改角色"""
        result = await self.orch.modify_roles(user_input, context)
        return {"success": result.success, "output": result.output, "error": result.error, "metadata": result.metadata}

    async def _task_generate_worldview(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：生成世界观"""
        result = await self.orch.generate_worldview(user_input, context)
        return {"success": result.success, "output": result.output, "error": result.error, "metadata": result.metadata}

    async def _task_update_canon(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：补充 Canon OS / 隐藏世界观。"""
        try:
            from ..world.canon_os import CanonOS

            work_path = context.get("work_path", "")
            if not work_path:
                return {"success": False, "output": {}, "error": "缺少作品目录，无法写入 Canon OS"}

            source = str(context.get("source_brief") or user_input or "").strip()
            source = self._strip_canon_instruction(source)
            if not source:
                return {"success": False, "output": {}, "error": "缺少隐藏世界观内容"}

            canon = CanonOS.load(work_path)
            sections = self._split_hidden_canon_sections(source)
            created = []
            for title, body in sections:
                canon_type = self._infer_canon_type(title, body)
                node = canon.register_node(
                    title=title,
                    actual_canon=body,
                    canon_type=canon_type,
                    public_surface=self._public_surface_for_hidden(title, body),
                    importance=9 if canon_type in {"hidden_world", "mystery", "secret"} else 7,
                    disclosure_window_start=0,
                    disclosure_window_end=0,
                    forbidden_before_chapter=0,
                )
                created.append(node)

            canon.save(work_path)
            payload = canon.to_dict()
            summary = f"已写入 Canon OS：{len(created)} 个隐藏设定节点"
            return {
                "success": True,
                "output": {
                    "raw_response": summary,
                    "content": summary,
                    "canon_os": payload,
                    "suggested_mode": "none",
                    "target_section": "canon",
                    "word_count": len(source),
                },
                "error": "",
            }
        except Exception as e:
            return {"success": False, "output": {}, "error": str(e)}

    async def _task_generate_timeline(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：生成时间线"""
        result = await self.orch.generate_timeline(user_input, context)
        return {"success": result.success, "output": result.output, "error": result.error, "metadata": result.metadata}

    async def _task_generate_outline(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：生成大纲"""
        result = await self.orch.generate_outline(user_input, context)
        return {"success": result.success, "output": result.output, "error": result.error, "metadata": result.metadata}

    async def _task_split_outline(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：拆分大纲"""
        result = await self.orch.split_outline(user_input, context)
        return {"success": result.success, "output": result.output, "error": result.error, "metadata": result.metadata}

    async def _task_generate_plot(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：生成剧情"""
        result = await self.orch.generate_plot("", context)
        return {"success": result.success, "output": result.output, "error": result.error}

    async def _task_rewrite_text(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：改写文本"""
        result = await self.orch.rewrite_text(user_input, context)
        return {"success": result.success, "output": result.output, "error": result.error, "metadata": result.metadata}

    async def _task_summarize_chapter(self, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """任务：摘要章节"""
        result = await self.orch.summarize_chapter(user_input, context)
        return {"success": result.success, "output": result.output, "error": result.error, "metadata": result.metadata}

    async def _task_generation(self, task_name: str, user_input: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """通用生成任务：analyze_chapter / expand_content / generate_dialogue / generate_title"""
        from ..core.tools import build_prompt

        try:
            prompts = build_prompt(
                intent=task_name,
                user_message=user_input,
                work_id=self.orch.work_id,
                novel_title=context.get("novel_title", ""),
                novel_genre=context.get("novel_genre", ""),
                chapter_title=context.get("chapter_title", ""),
                chapter_excerpt=context.get("chapter_excerpt", ""),
                work_context=context,
                recent_chapters=context.get("recent_chapters", []),
            )

            response, metadata = await self.orch._complete_prompt_with_context_os_async(
                task_name,
                self.orch._context_stage_for_intent(task_name),
                user_input,
                context,
                prompts,
            )

            return {"success": True, "output": {"raw_response": response}, "error": "", "metadata": metadata}
        except Exception as e:
            return {"success": False, "output": {}, "error": str(e)}


    def _validate_timeline_for_chapter(self, context: Dict[str, Any]) -> ValidationResult:
        """验证时间线"""
        timeline_data = context.get("timeline", [])
        if timeline_data:
            if isinstance(timeline_data, str):
                # 尝试解析字符串格式的时间线
                pass
            elif isinstance(timeline_data, list):
                self.orch.timeline_validator.load_timeline(timeline_data)

        return ValidationResult(valid=True)

    def _update_memory_after_chapter(self, chapter: ChapterOutput, context: Dict[str, Any]) -> None:
        """章节完成后更新记忆"""
        try:
            # 添加章节摘要到记忆
            self.orch.memory_system.add_memory(
                work_id=self.orch.work_id,
                memory_type="chapter_summary",
                content=f"章节摘要: {chapter.summary}",
                metadata={
                    "word_count": chapter.word_count,
                },
            )

            # 添加涉及角色到记忆
            for char_name in chapter.characters_involved:
                self.orch.memory_system.add_memory(
                    work_id=self.orch.work_id,
                    memory_type="character_appearance",
                    content=f"角色 {char_name} 出现在本章节",
                    metadata={
                        "character": char_name,
                    },
                )
        except Exception as e:
            _logger.error(f"Memory update error: {e}")

    def _update_goals_after_chapter(self, chapter: ChapterOutput, plot_decision) -> None:
        """章节完成后更新角色目标进度"""
        try:
            gm = self.orch.goal_manager
            for char_name in getattr(chapter, "characters_involved", []) or []:
                goals = gm.get_active_goals(self.orch.work_id, char_name)
                for g in goals:
                    delta = 0.05 + (0.05 * getattr(chapter, "word_count", 0) / 1000)
                    gm.update_progress(g.id, min(0.15, delta),
                                       event=f"第{getattr(chapter, 'word_count', 0)}字章节完成")
        except Exception as e:
            _logger.error(f"Goal update error: {e}")

    def _detect_conflicts_after_chapter(self, chapter: ChapterOutput) -> None:
        """章节完成后检测新冲突"""
        try:
            cm = self.orch.conflict_manager
            new_conflicts = cm.detect_and_create_conflicts(self.orch.work_id)
            if new_conflicts:
                _logger.info(f"Auto-detected {len(new_conflicts)} new conflicts")
        except Exception as e:
            _logger.error(f"Conflict detection error: {e}")

    async def decide_plot_direction(
        self,
        state: StoryState,
        context: Dict[str, Any],
    ) -> PlotDecision:
        """
        Plot Agent: 决定剧情走向（使用增强版 PlotAgent）
        """
        return await self.orch.plot_agent.decide_next(state, context)

    async def decide_character_actions(
        self,
        plot_decision: PlotDecision,
        state: StoryState,
        context: Dict[str, Any],
    ) -> List[CharacterDecision]:
        """
        Character Agent: 决定角色行为（使用 CharacterBrain）
        """
        decisions = []

        # 获取涉及的角色数据
        characters_data = context.get("characters", {})
        if not characters_data:
            return decisions

        # 构建 plot 数据
        plot_data = {
            "description": plot_decision.description,
            "goal": plot_decision.title,
            "conflict": getattr(plot_decision, 'conflict', ''),
            "events": getattr(plot_decision, 'events', []),
        }

        # 为每个主要角色调用 CharacterBrain
        for char_id, char_data in list(characters_data.items())[:3]:  # 最多3个角色
            try:
                # 构建 Character 对象
                from ..character.character import Character, StaticSetting, DynamicState, RelationshipNetwork

                static_data = char_data.get("static", {}) if isinstance(char_data, dict) else {}
                dynamic_data = char_data.get("dynamic", {}) if isinstance(char_data, dict) else {}
                rel_data = char_data.get("relationships", {}) if isinstance(char_data, dict) else {}

                char = Character(
                    id=char_id,
                    work_id=self.orch.work_id,
                    static=StaticSetting(
                        name=static_data.get("name", char_id),
                        identity=static_data.get("identity", "配角"),
                        personality=static_data.get("personality", ""),
                        **{k: v for k, v in static_data.items() if k not in ["name", "identity", "personality"]},
                    ),
                    dynamic=DynamicState(**dynamic_data) if dynamic_data else DynamicState(),
                    relationships=RelationshipNetwork() if not rel_data else RelationshipNetwork(),
                )

                # 调用 CharacterBrain
                brain = self.orch.character_brain
                raw_decision = brain.decide_action(char, plot_data, self.orch.work_id)

                # 转换为 CharacterDecision
                decision = CharacterDecision(
                    character_name=char.static.name,
                    action=raw_decision.get("action", ""),
                    dialogue=raw_decision.get("dialogue", ""),
                    motivation=raw_decision.get("reasoning", ""),
                    emotional_state=str(raw_decision.get("emotion_changes", {})),
                )
                decisions.append(decision)

            except Exception as e:
                _logger.error(f"Character decision error for {char_id}: {e}")
                # 失败时使用简单决策
                char_name = char_data.get("static", {}).get("name", char_id) if isinstance(char_data, dict) else str(char_data)
                decision = CharacterDecision(
                    character_name=char_name,
                    action=f"参与剧情：{plot_decision.title}",
                    motivation="推进剧情发展",
                    emotional_state="专注",
                )
                decisions.append(decision)

        return decisions

    async def check_world_constraints(
        self,
        plot_decision: PlotDecision,
        character_decisions: List[CharacterDecision],
        context: Dict[str, Any],
    ) -> Optional[WorldConstraints]:
        """
        World Agent: 检查规则约束
        """
        if self.orch._world_agent is None:
            return None

        constraints = WorldConstraints(
            power_limitations=[],
            taboos=self.orch._world_agent.taboos[:5],
            faction_rules=[],
            geography_notes=[],
        )

        return constraints

    def retrieve_memory_context(self, query: str) -> str:
        """检索记忆上下文"""
        try:
            return self.orch.memory_system.get_relevant_context(
                work_id=self.orch.work_id,
                query=query,
                max_tokens=1000,
            )
        except Exception as e:
            _logger.error(f"Memory retrieval error: {e}")
            return ""

    async def generate_plot(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """生成剧情"""
        # 使用现有的 plot_engine 生成
        genre = context.get("novel_genre", "其他")
        conflict_types = get_suitable_conflict_types(genre)

        plots = []
        for conflict_type in conflict_types[:3]:
            plot = generate_plot_from_template(
                conflict_type,
                char_name=context.get("protagonist_name", "主角"),
                target_name="对手",
                difficulty=5,
                urgency=5,
            )
            plots.append(plot.to_dict())

        return OrchestratorResult(
            success=True,
            intent="generate_plot",
            output={"plots": plots},
        )

    async def generate_roles(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """生成角色"""
        from ..core.tools import build_prompt

        # 构建提示
        prompts = build_prompt(
            intent="generate_roles",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            work_context=self._build_work_context(context),
        )

        # 调用 LLM
        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "roles", "roles_generation", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="generate_roles",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def modify_roles(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """修改角色"""
        from ..core.tools import build_prompt

        # 构建提示
        prompts = build_prompt(
            intent="modify_roles",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            work_context=self._build_work_context(context),
        )

        # 调用 LLM
        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "roles", "roles_generation", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="modify_roles",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def generate_worldview(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """生成世界观"""
        from ..core.tools import build_prompt

        prompts = build_prompt(
            intent="generate_worldview",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            work_context=self._build_work_context(context),
        )

        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "worldview", "worldview_generation", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="generate_worldview",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def generate_timeline(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """生成时间线"""
        from ..core.tools import build_prompt

        prompts = build_prompt(
            intent="generate_timeline",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            work_context=self._build_work_context(context),
        )

        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "timeline", "timeline_generation", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="generate_timeline",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def generate_outline(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """生成大纲"""
        from ..core.tools import build_prompt

        prompts = build_prompt(
            intent="generate_outline",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            work_context=self._build_work_context(context),
        )

        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "outline", "outline_generation", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="generate_outline",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def split_outline(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """拆分大纲为章节"""
        from ..core.tools import build_prompt

        prompts = build_prompt(
            intent="split_outline",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            work_context=self._build_work_context(context),
        )

        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "outline", "outline_generation", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="split_outline",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def rewrite_text(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """改写文本"""
        from ..core.tools import build_prompt

        prompts = build_prompt(
            intent="rewrite_text",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            chapter_excerpt=context.get("chapter_excerpt", ""),
            work_context=self._build_work_context(context),
        )

        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "rewrite", "rewrite_text", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="rewrite_text",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def summarize_chapter(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """摘要章节"""
        from ..core.tools import build_prompt

        prompts = build_prompt(
            intent="summarize_chapter",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            chapter_excerpt=context.get("chapter_excerpt", ""),
            work_context=self._build_work_context(context),
        )

        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "summarize", "summarize_chapter", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="summarize_chapter",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def check_consistency(
        self,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """检查一致性"""
        from ..core.tools import build_prompt

        prompts = build_prompt(
            intent="check_consistency",
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            # 之前漏传了正文：用户说「检查这一章」，模型手上却没这一章，
            # 只能凭角色/世界观泛泛而谈。补上（与 summarize_chapter 对齐）。
            chapter_excerpt=context.get("chapter_excerpt", ""),
            work_context=self._build_work_context(context),
        )

        # 把事实账本附在提示词末尾：模型要做数字对账，手上得先有数。
        # 否则它只能凭正文自己的说法判断，两处数字打架它看不见。
        facts = context.get("facts")
        if not isinstance(facts, dict) or not facts:
            facts = load_facts(context.get("work_path", ""))
        if facts:
            brief = numeric_drift.summarize_facts(facts)
            if brief:
                prompts = dict(prompts)
                prompts["user"] = prompts["user"] + "\n\n" + "\n".join(brief)

        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            "consistency", "check_consistency", user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent="check_consistency",
            output={"raw_response": response},
            metadata=metadata,
        )

    async def handle_general_intent(
        self,
        intent: str,
        user_input: str,
        context: Dict[str, Any],
    ) -> OrchestratorResult:
        """处理通用意图"""
        from ..core.tools import build_prompt

        prompts = build_prompt(
            intent=intent,
            user_message=user_input,
            work_id=self.orch.work_id,
            novel_title=context.get("novel_title", "未命名"),
            novel_genre=context.get("novel_genre", "其他"),
            work_context=self._build_work_context(context),
        )

        response, metadata = await self.orch._complete_prompt_with_context_os_async(
            intent, self.orch._context_stage_for_intent(intent), user_input, context, prompts
        )

        return OrchestratorResult(
            success=True,
            intent=intent,
            output={"raw_response": response},
            metadata=metadata,
        )

    def _build_work_context(self, context: Dict[str, Any]):
        """构建 WorkContext 对象"""
        from ..core.agent_state import WorkContext
        roles = context.get("roles", "")
        _logger.info(f"_build_work_context: context keys={list(context.keys())}, roles_len={len(str(roles))}, roles_preview={str(roles)[:200]}")
        return WorkContext(
            roles=roles,
            worldview=context.get("worldview", ""),
            timeline=context.get("timeline", ""),
            outline=context.get("outline", ""),
            settings=context.get("settings", ""),
            background=context.get("background", ""),
            timeview=context.get("timeview", ""),
        )

    @staticmethod
    def _attach_source_brief(context: Dict[str, Any], user_input: str, intents: List[str]) -> Dict[str, Any]:
        """Preserve long user-provided creative settings as hard project context."""
        if not user_input:
            return context

        creative_intents = {
            "create_work",
            "generate_worldview",
            "update_canon",
            "generate_roles",
            "modify_roles",
            "generate_outline",
            "generate_timeline",
            "split_outline",
            "generate_plot",
        }
        if not (creative_intents & {str(i) for i in intents if i}):
            return context

        next_context = dict(context)
        source_brief = str(next_context.get("source_brief") or user_input).strip()
        if source_brief:
            next_context["source_brief"] = source_brief

        background = str(next_context.get("background") or "").strip()
        if source_brief and source_brief not in background:
            if background:
                background = f"{background}\n\n【本次原始创作设定】\n{source_brief}"
            else:
                background = source_brief
        next_context["background"] = background
        return next_context

    def _strip_canon_instruction(self, text: str) -> str:
        """Remove trailing UI command text from a hidden-canon brief."""
        text = str(text or "").strip()
        patterns = [
            r'\s*按照.*?(补充|完善|更新|写入).*?隐藏.*?世界观[。！？\s]*$',
            r'\s*按照.*?(补充|完善|更新|写入).*?隐藏.*?设定[。！？\s]*$',
            r'\s*请.*?(补充|完善|更新|写入).*?(Canon|canon|隐藏.*?世界观|隐藏.*?设定)[。！？\s]*$',
        ]
        for pattern in patterns:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE | re.DOTALL).strip()
        return text

    def _split_hidden_canon_sections(self, text: str) -> List[tuple]:
        """Split a long hidden-world brief into Canon nodes by chapter-style headings."""
        text = str(text or "").strip()
        matches = list(re.finditer(r'(第[一二三四五六七八九十百千\d]+章\s+[^\n]+)', text))
        sections: List[tuple] = []
        if not matches:
            return [("隐藏世界观补充", text)] if text else []
        for index, match in enumerate(matches):
            title = match.group(1).strip()
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            body = text[start:end].strip(" \n\t-⸻")
            if body:
                clean_title = re.sub(r'^第[一二三四五六七八九十百千\d]+章\s+', "", title).strip() or title
                sections.append((clean_title, body))
        return sections or [("隐藏世界观补充", text)]

    def _infer_canon_type(self, title: str, body: str) -> str:
        text = f"{title}\n{body}"
        if any(keyword in text for keyword in ["终极真相", "真正含义", "最大谜团", "源究竟"]):
            return "mystery"
        if any(keyword in text for keyword in ["真正的太阳系", "控制太阳系", "隐藏世界", "外星AI"]):
            return "hidden_world"
        if any(keyword in text for keyword in ["阿诺亚", "林川"]):
            return "character_fact"
        if any(keyword in text for keyword in ["远古", "历史", "见证"]):
            return "history"
        if any(keyword in text for keyword in ["真正的冲突", "文明应该", "意义"]):
            return "theme"
        if any(keyword in text for keyword in ["源"]):
            return "mystery"
        return "hidden_world"

    def _public_surface_for_hidden(self, title: str, body: str) -> str:
        """Keep hidden canon mostly private while preserving a harmless public handle."""
        if "源" in title:
            return "源在公开世界中只是起点、开始或文明起源的普通概念。"
        if "太阳系" in title:
            return "太阳系文明表面上由共同体和现代AI自然管理。"
        if "阿诺亚" in title:
            return "阿诺亚是一个与远古历史有关的特殊AI。"
        if "林川" in title:
            return "林川的出生与阿诺亚的长期计划有关。"
        return title
