#!/usr/bin/env python3
"""v7.5 P0: conservative intent arbitration guardrails."""

import unittest
from unittest.mock import patch

from python_langgraph.agent_os.ambiguity_gate import AmbiguityGate
from python_langgraph.agent_os.models import GoalRequest
from python_langgraph.agent_os.state_snapshot import ProjectStateSnapshot
from python_langgraph.intent.intent_router import IntentDomain, IntentResult, IntentRouter
from python_langgraph.planner import plan


class GoalExtractionAndConflictRulesTest(unittest.TestCase):
    def test_regex_goal_facts_preserves_constrained_canon_update(self):
        from python_langgraph.intent.goal_extractor import regex_goal_facts

        facts = regex_goal_facts(
            "不要动公开世界观，只补充隐藏世界观：源是真正的宇宙本源",
            {
                "reason": "用户明确操作隐藏世界观/Canon OS，应写入 Canon OS",
                "steps": [{"target_asset": "canon_os"}],
            },
        )

        self.assertEqual(facts.target_assets, ["canon_os", "public_worldview"])
        self.assertEqual(facts.operations, ["append"])
        self.assertIn("public_worldview_readonly", facts.constraints)
        self.assertIn("limit_changes_to_requested_assets", facts.constraints)
        self.assertEqual(facts.forbidden_actions, ["modify_public_worldview"])
        self.assertEqual(facts.risk_level, "medium")
        self.assertEqual(facts.conflicts, [])

    def test_regex_goal_facts_preserves_readonly_check(self):
        from python_langgraph.intent.goal_extractor import regex_goal_facts

        facts = regex_goal_facts(
            "检查这一章但不要修改正文",
            {"reason": "检查", "steps": [{"target_asset": "chapter"}]},
        )

        self.assertEqual(facts.operations, ["query"])
        self.assertIn("readonly_analysis", facts.constraints)
        self.assertIn("no_modify_assets", facts.forbidden_actions)

    def test_conflict_rules_catch_delete_with_no_modify(self):
        from python_langgraph.intent.conflict_rules import detect_conflicts
        from python_langgraph.intent.goal_extractor import GoalFacts

        reasons = detect_conflicts(
            GoalFacts(
                target_assets=["chapter"],
                operations=["delete"],
                constraints=["readonly_analysis"],
                forbidden_actions=["no_modify_assets"],
                risk_level="high",
                confidence=0.82,
            ),
            candidates=["delete_chapter"],
            confidence=0.82,
        )

        self.assertTrue(any("删除" in reason and "禁止修改" in reason for reason in reasons))

    def test_conflict_rules_catch_write_with_readonly(self):
        from python_langgraph.intent.conflict_rules import detect_conflicts
        from python_langgraph.intent.goal_extractor import GoalFacts

        reasons = detect_conflicts(
            GoalFacts(
                target_assets=["chapter"],
                operations=["write"],
                constraints=["readonly_analysis"],
                risk_level="medium",
                confidence=0.82,
            ),
            candidates=["write_chapter"],
            confidence=0.82,
        )

        self.assertTrue(any("写入" in reason and "只读" in reason for reason in reasons))


class ConversationStateTest(unittest.TestCase):
    def test_resolves_previous_goal_from_goal_stack(self):
        from python_langgraph.intent.conversation_state import ConversationState

        state = ConversationState.from_context({
            "conversation_state": {
                "goal_stack": [
                    {"raw_text": "重写第一章", "primary_intent": "rewrite_text", "target_assets": ["chapter"]}
                ]
            }
        })

        resolution = state.resolve("上次那个别整个重来")

        self.assertFalse(resolution.unresolved)
        self.assertEqual(resolution.references[0]["kind"], "goal")
        self.assertEqual(resolution.references[0]["raw_text"], "重写第一章")
        self.assertIn("重写第一章", resolution.resolved_text)

    def test_resolves_ordinal_character_from_recent_artifacts(self):
        from python_langgraph.intent.conversation_state import ConversationState

        state = ConversationState.from_context({
            "roles": '{"items":[{"name":"林越"},{"name":"苏晴"}]}'
        })

        resolution = state.resolve("把第二个角色的设定改一下")

        self.assertFalse(resolution.unresolved)
        self.assertEqual(resolution.references[0]["kind"], "character")
        self.assertEqual(resolution.references[0]["name"], "苏晴")
        self.assertIn("苏晴", resolution.resolved_text)

    def test_unresolved_ordinal_character_requires_clarification(self):
        from python_langgraph.intent.conversation_state import ConversationState

        resolution = ConversationState.from_context({}).resolve("把第二个角色的设定改一下")

        self.assertTrue(resolution.unresolved)
        self.assertIn("第二个角色", resolution.reason)

    def test_high_risk_multi_step_request_is_not_conflict_by_count_alone(self):
        from python_langgraph.intent.conflict_rules import detect_conflicts
        from python_langgraph.intent.goal_extractor import GoalFacts

        reasons = detect_conflicts(
            GoalFacts(risk_level="high", confidence=0.9),
            candidates=["delete_chapter", "write_chapter"],
            confidence=0.9,
        )

        self.assertNotIn("高风险请求存在多个候选意图", reasons)

    def test_close_disagreeing_source_votes_raise_high_risk_conflict(self):
        from python_langgraph.intent.conflict_rules import detect_conflicts
        from python_langgraph.intent.goal_extractor import GoalFacts

        reasons = detect_conflicts(
            GoalFacts(risk_level="high", confidence=0.84),
            candidates=["delete_chapter", "write_chapter"],
            confidence=0.84,
            source_votes=[
                {"source": "intent_decision", "intent": "delete_chapter", "confidence": 0.84},
                {"source": "intent_router", "intent": "write_chapter", "confidence": 0.8},
            ],
        )

        self.assertIn("高风险请求的意图来源判断接近且不一致", reasons)


class LLMGoalExtractionTest(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_goal_uses_fast_path_without_llm(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        calls = []

        async def fake_llm(_system, _user):
            calls.append(True)
            return "{}"

        facts = await extract_goal_facts(
            "写第一章",
            {"reason": "明确写章节", "steps": [{"target_asset": "chapter"}]},
            context={},
            model_config={},
            llm_fn=fake_llm,
        )

        self.assertEqual(calls, [])
        self.assertEqual(facts.target_assets, ["chapter"])
        self.assertIn("write", facts.operations)

    async def test_explicit_multi_step_goal_does_not_use_llm_by_count_alone(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        calls = []

        async def fake_llm(_system, _user):
            calls.append(True)
            return "{}"

        facts = await extract_goal_facts(
            "删除第六章，然后写第七章",
            {"reason": "明确的顺序任务", "steps": [{"target_asset": "chapter"}]},
            context={},
            model_config={},
            candidate_intents=["delete_chapter", "write_chapter"],
            llm_fn=fake_llm,
        )

        self.assertEqual(calls, [])
        self.assertEqual(facts.risk_level, "high")

    async def test_weak_semantic_match_upgrades_to_llm(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        calls = []

        async def fake_llm(_system, _user):
            calls.append(True)
            return """{
                "primary_intent": "creative_edit",
                "raw_intent": "rebalance_character_focus",
                "requires_planning": true,
                "target_assets": ["characters", "chapter"],
                "operations": ["update"],
                "risk_level": "medium",
                "confidence": 0.9
            }"""

        facts = await extract_goal_facts(
            "把主角的戏份改少点，重点给配角",
            {"reason": "弱规则命中", "steps": []},
            context={},
            model_config={},
            candidate_intents=["creative_edit"],
            llm_fn=fake_llm,
        )

        self.assertEqual(len(calls), 1)
        self.assertEqual(facts.primary_intent, "creative_edit")
        self.assertTrue(facts.requires_planning)
        self.assertEqual(facts.source, "merged")

    async def test_unknown_llm_goal_intent_normalizes_to_creative_edit(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        async def fake_llm(_system, _user):
            return """{
                "primary_intent": "merge_characters",
                "target_assets": ["characters"],
                "operations": ["update"],
                "risk_level": "high",
                "confidence": 0.92
            }"""

        facts = await extract_goal_facts(
            "把这两个角色合成一个",
            {"reason": "开放创作修改", "steps": []},
            context={},
            model_config={},
            llm_fn=fake_llm,
        )

        self.assertEqual(facts.primary_intent, "creative_edit")
        self.assertEqual(facts.raw_intent, "merge_characters")
        self.assertTrue(facts.requires_planning)

    async def test_local_model_without_api_key_can_use_llm_goal_extraction(self):
        from python_langgraph.intent.goal_extractor import GoalFacts, extract_goal_facts

        calls = []

        async def fake_llm_goal_facts(*_args, **_kwargs):
            calls.append(True)
            return GoalFacts(
                target_assets=["chapter"],
                operations=["query"],
                confidence=0.87,
                reason="本地模型解析完成",
            )

        with patch(
            "python_langgraph.intent.goal_extractor.llm_goal_facts",
            new=fake_llm_goal_facts,
        ):
            facts = await extract_goal_facts(
                "上次那个怎么处理",
                {"reason": "模糊追问", "steps": []},
                context={"active_goal": {"target_assets": ["chapter"]}},
                model_config={
                    "provider": "local_openai_compatible",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "model": "qwen-local",
                },
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(facts.confidence, 0.87)

    async def test_low_confidence_goal_uses_llm_and_merges_facts(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        calls = []

        async def fake_llm(_system, _user):
            calls.append(True)
            return """{
                "target_assets": ["chapter"],
                "operations": ["query"],
                "constraints": ["preserve_existing_content"],
                "forbidden_actions": ["regenerate_existing_assets"],
                "risk_level": "medium",
                "confidence": 0.88,
                "conflicts": [],
                "reason": "结合 active_goal 解析代词"
            }"""

        facts = await extract_goal_facts(
            "上次那个别给它整个重来",
            {"reason": "模糊追问", "steps": []},
            context={"active_goal": {"target_assets": ["chapter"], "primary_intent": "rewrite_text"}},
            model_config={},
            llm_fn=fake_llm,
        )

        self.assertEqual(len(calls), 1)
        self.assertIn("chapter", facts.target_assets)
        self.assertIn("regenerate_existing_assets", facts.forbidden_actions)
        self.assertEqual(facts.risk_level, "medium")
        self.assertEqual(facts.confidence, 0.88)

    async def test_vague_reference_without_active_goal_must_not_trust_llm_confidence(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        calls = []

        async def overconfident_llm(_system, _user):
            calls.append(True)
            return """{
                "target_assets": ["chapter"],
                "operations": ["write"],
                "risk_level": "low",
                "confidence": 0.95,
                "conflicts": []
            }"""

        facts = await extract_goal_facts(
            "上次那个继续写",
            {"reason": "模糊追问", "steps": []},
            context={},
            model_config={},
            llm_fn=overconfident_llm,
        )

        self.assertEqual(calls, [])
        self.assertTrue(any("活动目标" in conflict for conflict in facts.conflicts))
        self.assertLess(facts.confidence, 0.65)

    async def test_llm_failure_falls_back_to_regex_facts(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        async def failing_llm(_system, _user):
            raise RuntimeError("goal extraction unavailable")

        facts = await extract_goal_facts(
            "上次那个别给它整个重来",
            {"reason": "模糊追问", "steps": []},
            context={"active_goal": {"target_assets": ["chapter"]}},
            model_config={},
            llm_fn=failing_llm,
        )

        self.assertEqual(facts.operations, ["query"])
        self.assertEqual(facts.confidence, 0.0)

    async def test_llm_operation_replaces_unknown_regex_query_placeholder(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        async def delete_llm(_system, _user):
            return """{
                "target_assets": ["chapter"],
                "operations": ["delete"],
                "risk_level": "high",
                "confidence": 0.9
            }"""

        facts = await extract_goal_facts(
            "把上次多出来的那份清理掉",
            {"reason": "未识别", "steps": []},
            context={"active_goal": {"target_assets": ["chapter"]}},
            model_config={},
            llm_fn=delete_llm,
        )

        self.assertEqual(facts.operations, ["delete"])

    async def test_llm_cannot_lower_regex_risk(self):
        from python_langgraph.intent.goal_extractor import extract_goal_facts

        calls = []

        async def low_risk_llm(_system, _user):
            calls.append(True)
            return """{
                "target_assets": ["chapter"],
                "operations": ["delete"],
                "risk_level": "low",
                "confidence": 0.9
            }"""

        facts = await extract_goal_facts(
            "只删除第六章，其他地方保持原样",
            {"reason": "删除章节", "steps": [{"target_asset": "chapter"}]},
            context={},
            model_config={},
            llm_fn=low_risk_llm,
        )

        self.assertEqual(len(calls), 1)
        self.assertEqual(facts.risk_level, "high")


class IntentArbitrationGuardrailTest(unittest.IsolatedAsyncioTestCase):
    def test_delete_chapter_is_a_registered_management_capability(self):
        from python_langgraph.intent.capability_registry import get_capability

        capability = get_capability("delete_chapter")

        self.assertIsNotNone(capability)
        self.assertEqual(capability.domain, "management")
        self.assertTrue(capability.is_side_effect)

    async def test_router_preserves_unknown_creative_intent_for_planning(self):
        async def fake_complete(**_kwargs):
            return """{
                "intents": ["merge_characters"],
                "detail": "把林越和苏晴合并成一个角色",
                "target_assets": ["characters"]
            }"""

        with patch("python_langgraph.core.llm.acomplete", new=fake_complete):
            result = await IntentRouter().route(
                "把林越和苏晴合并成一个角色",
                model_config={"api_key": "test", "model": "fake"},
            )

        self.assertEqual(result.action, "creative_edit")
        self.assertEqual(result.raw_intent, "merge_characters")
        self.assertEqual(result.target_assets, ["characters"])
        self.assertTrue(result.requires_planning)

    async def test_router_uses_configured_local_model_without_api_key(self):
        calls = []

        async def fake_complete(**_kwargs):
            calls.append(True)
            return '{"intents":["rebalance_character_focus"],"target_assets":["characters"]}'

        with patch("python_langgraph.core.llm.acomplete", new=fake_complete):
            result = await IntentRouter().route(
                "把主角戏份压低一些，让配角承担主线",
                model_config={
                    "provider": "local_openai_compatible",
                    "model": "local-model",
                    "base_url": "http://127.0.0.1:11434/v1",
                },
            )

        self.assertEqual(calls, [True])
        self.assertEqual(result.action, "creative_edit")
        self.assertTrue(result.requires_planning)

    async def test_router_strong_known_intent_skips_llm_even_when_configured(self):
        calls = []

        async def fake_complete(**_kwargs):
            calls.append(True)
            return '{"intents":["write_chapter"]}'

        with patch("python_langgraph.core.llm.acomplete", new=fake_complete):
            result = await IntentRouter().route(
                "写第一章",
                model_config={"api_key": "test", "model": "fake"},
            )

        self.assertEqual(result.action, "write_chapter")
        self.assertGreaterEqual(result.confidence, 0.85)
        self.assertEqual(calls, [])

    async def test_llm_semantic_frame_is_authoritative_over_regex_intent(self):
        from python_langgraph.intent.decision_packet import IntentArbiter
        from python_langgraph.intent.goal_extractor import GoalFacts
        from python_langgraph.intent.intent_decision import IntentDecision

        packet = await IntentArbiter().decide(
            "把这一段压短并保持原意",
            model_config={},
            context={},
            intent_decision=IntentDecision(
                primary_intent="write_chapter",
                target_asset="chapter",
                confidence=0.9,
                all_intents=["write_chapter"],
            ),
            router_result=IntentResult(
                domain=IntentDomain.NOVEL,
                action="write_chapter",
                confidence=0.7,
                detail="regex",
                all_actions=["write_chapter"],
            ),
            goal_request=GoalFacts(
                primary_intent="rewrite_text",
                target_assets=["chapter"],
                operations=["update"],
                risk_level="high",
                confidence=0.91,
                source="llm",
                reason="模型理解为压缩改写",
            ),
        )

        self.assertEqual(packet.primary_intent, "rewrite_text")
        self.assertEqual(packet.source, "llm")
        self.assertEqual(packet.semantic_frame["primary_intent"], "rewrite_text")
        self.assertEqual(packet.risk_level, "high")

    async def test_unknown_input_does_not_fallback_to_write_chapter(self):
        result = await IntentRouter().route("嗯，感觉还行", model_config={})

        self.assertEqual(result.domain, IntentDomain.CHAT)
        self.assertEqual(result.action, "chat")
        self.assertNotIn("write_chapter", result.all_actions)
        self.assertLess(result.confidence, 0.65)

    async def test_explicit_chapter_write_still_routes_to_write_chapter(self):
        result = await IntentRouter().route("写第一章", model_config={})

        self.assertEqual(result.action, "write_chapter")
        self.assertIn("write_chapter", result.all_actions)
        self.assertGreaterEqual(result.confidence, 0.65)

    def test_zero_confidence_goal_is_not_executed_directly(self):
        request = GoalRequest(
            raw_text="按这个来",
            goal_type="query",
            target_assets=[],
            operations=["query"],
            risk_level="low",
            confidence=0.0,
        )

        decision = AmbiguityGate().decide(request, ProjectStateSnapshot())

        self.assertEqual(decision.action, "preview")
        self.assertEqual(decision.risk_level, "medium")
        self.assertTrue(any("置信度" in reason for reason in decision.reasons))

    async def test_intent_arbiter_builds_unified_packet_for_constrained_canon_update(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide(
            "不要动公开世界观，只补充隐藏世界观：源是真正的宇宙本源",
            model_config={},
            context={},
        )

        self.assertEqual(packet.primary_intent, "update_canon")
        self.assertIn("canon_os", packet.target_assets)
        self.assertIn("public_worldview", packet.target_assets)
        self.assertIn("append", packet.operations)
        self.assertIn("modify_public_worldview", packet.forbidden_actions)
        self.assertIn("public_worldview_readonly", packet.constraints)
        self.assertEqual(packet.risk_level, "medium")
        self.assertEqual(packet.execution_contract["risk_level"], "medium")
        self.assertIn("modify_public_worldview", packet.execution_contract["forbidden_actions"])
        self.assertFalse(packet.requires_clarification)
        self.assertTrue(any(vote["source"] == "intent_decision" for vote in packet.source_votes))

    async def test_explicit_outline_generation_is_executable_without_llm(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide(
            "先生成第一卷故事的完整大纲",
            model_config={},
            context={},
        )

        self.assertEqual(packet.primary_intent, "generate_outline")
        self.assertEqual(packet.target_assets, ["outline"])
        self.assertIn("write", packet.operations)
        self.assertGreaterEqual(packet.confidence, 0.65)
        self.assertFalse(packet.requires_clarification)

    async def test_missing_outline_range_is_executable_without_llm(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide(
            "补充缺失的第11章到第15章大纲",
            model_config={},
            context={},
        )

        self.assertEqual(packet.primary_intent, "generate_outline")
        self.assertIn("outline", packet.target_assets)
        self.assertIn("append", packet.operations)
        self.assertGreaterEqual(packet.confidence, 0.65)
        self.assertFalse(packet.requires_clarification)

    async def test_intent_arbiter_marks_ambiguous_low_confidence_chat_for_clarification(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide("按这个来", model_config={}, context={})

        self.assertEqual(packet.primary_intent, "chat")
        self.assertTrue(packet.requires_clarification)
        self.assertLess(packet.confidence, 0.65)
        self.assertTrue(any("置信度" in reason for reason in packet.ambiguity_reasons))

    async def test_planner_attaches_decision_packet(self):
        result = await plan("补充隐藏世界观：源是太阳系真相", model_config={}, context={})

        self.assertEqual(result["intent"], "update_canon")
        self.assertIn("decision_packet", result)
        self.assertEqual(result["decision_packet"]["primary_intent"], "update_canon")
        self.assertIn("canon_os", result["decision_packet"]["target_assets"])

    async def test_constraint_overrides_update_words_for_readonly_check(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide("检查这一章但不要修改正文", model_config={}, context={})

        self.assertEqual(packet.primary_intent, "check_consistency")
        self.assertIn("chapter", packet.target_assets)
        self.assertIn("no_modify_assets", packet.forbidden_actions)
        self.assertIn("readonly_analysis", packet.constraints)
        self.assertNotIn("update", packet.operations)
        self.assertNotIn("write", packet.operations)
        self.assertFalse(packet.requires_clarification)

    async def test_regenerate_without_overwrite_conflict_requires_clarification(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide("重写第一章但不要覆盖旧章节", model_config={}, context={})

        self.assertEqual(packet.primary_intent, "rewrite_text")
        self.assertIn("chapter", packet.target_assets)
        self.assertIn("regenerate", packet.operations)
        self.assertIn("overwrite_existing_assets", packet.forbidden_actions)
        self.assertTrue(packet.requires_clarification)
        self.assertTrue(any("约束" in reason and "冲突" in reason for reason in packet.ambiguity_reasons))

    async def test_delete_with_no_modify_conflict_requires_clarification(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide(
            "删除第六章但不要修改任何内容",
            model_config={},
            context={},
        )

        self.assertIn("delete", packet.operations)
        self.assertIn("no_modify_assets", packet.forbidden_actions)
        self.assertTrue(packet.requires_clarification)
        self.assertTrue(any("删除" in reason and "冲突" in reason for reason in packet.ambiguity_reasons))

    async def test_model_reported_conflict_is_preserved_by_arbiter(self):
        from python_langgraph.intent.decision_packet import IntentArbiter
        from python_langgraph.intent.goal_extractor import GoalFacts

        packet = await IntentArbiter().decide(
            "把它处理一下",
            model_config={},
            context={},
            goal_request=GoalFacts(
                target_assets=["chapter"],
                operations=["update"],
                risk_level="medium",
                confidence=0.86,
                conflicts=["当前目标与上一轮确认范围不一致"],
            ),
        )

        self.assertTrue(packet.requires_clarification)
        self.assertIn("当前目标与上一轮确认范围不一致", packet.ambiguity_reasons)

    async def test_high_intent_confidence_does_not_hide_low_goal_fact_confidence(self):
        from python_langgraph.intent.decision_packet import IntentArbiter
        from python_langgraph.intent.goal_extractor import GoalFacts

        packet = await IntentArbiter().decide(
            "把这个处理一下",
            model_config={},
            context={},
            router_result=IntentResult(
                domain=IntentDomain.NOVEL,
                action="rewrite_text",
                confidence=0.9,
                detail="把这个处理一下",
                all_actions=["rewrite_text"],
            ),
            goal_request=GoalFacts(
                target_assets=[],
                operations=["query"],
                risk_level="low",
                confidence=0.0,
            ),
        )

        self.assertLess(packet.confidence, 0.65)
        self.assertEqual(packet.semantic_frame["confidence"], packet.confidence)
        self.assertTrue(packet.requires_clarification)
        self.assertTrue(any("置信度较低" in reason for reason in packet.ambiguity_reasons))

    async def test_clarification_packet_offers_safe_options_for_ambiguous_followup(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide("继续", model_config={}, context={})

        self.assertTrue(packet.requires_clarification)
        self.assertIn("clarification", packet.to_dict())
        self.assertIn("请选择", packet.clarification["prompt"])
        self.assertEqual(packet.clarification["default_action"], "ask_user")
        self.assertGreaterEqual(len(packet.clarification["options"]), 2)
        self.assertTrue(
            any(option["intent"] == "write_chapter" for option in packet.clarification["options"])
        )

    async def test_clarification_packet_respects_conflicting_overwrite_constraint(self):
        from python_langgraph.intent.decision_packet import IntentArbiter

        packet = await IntentArbiter().decide("重写第一章但不要覆盖旧章节", model_config={}, context={})

        self.assertTrue(packet.requires_clarification)
        self.assertEqual(packet.clarification["default_action"], "ask_user")
        self.assertTrue(
            any(option["intent"] == "rewrite_text" for option in packet.clarification["options"])
        )
        self.assertTrue(
            any(option["intent"] == "write_chapter" for option in packet.clarification["options"])
        )


if __name__ == "__main__":
    unittest.main()
