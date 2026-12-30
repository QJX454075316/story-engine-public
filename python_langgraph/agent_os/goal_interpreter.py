"""Goal interpreter for Agent OS.

This is intentionally deterministic and cheap. It enriches existing intent
decisions with user constraints, forbidden actions, success criteria, and risk.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from ..intent.intent_decision import decide_intent
from .models import GoalRequest


class GoalInterpreter:
    """Convert raw user text into a goal-level request."""

    def interpret(self, text: str, context: Dict[str, Any] | None = None) -> GoalRequest:
        context = context or {}
        raw = str(text or "").strip()
        decision = decide_intent(raw, context)

        target_assets = self._target_assets(raw, decision.to_dict())
        operations = self._operations(raw, target_assets)
        constraints = self._constraints(raw, target_assets)
        forbidden = self._forbidden_actions(raw, target_assets)
        success = self._success_criteria(raw, target_assets, operations)
        goal_type = self._goal_type(raw, target_assets, operations)
        risk = self._risk_level(raw, target_assets, operations, forbidden)
        confidence = max(float(decision.confidence or 0.0), self._rule_confidence(target_assets, operations))

        return GoalRequest(
            raw_text=raw,
            goal_type=goal_type,
            target_assets=target_assets,
            operations=operations,
            constraints=constraints,
            forbidden_actions=forbidden,
            success_criteria=success,
            risk_level=risk,
            confidence=confidence,
            reason=decision.reason,
        )

    def _target_assets(self, text: str, decision: Dict[str, Any]) -> List[str]:
        assets: List[str] = []
        for step in decision.get("steps") or []:
            asset = self._normalize_asset(step.get("target_asset"))
            if asset:
                assets.append(asset)

        checks = [
            # 裸「真相/秘密/伏笔」几乎出现在所有小说简介里，只描述剧情内容而非
            # “更新隐藏设定”的意图，不能作为 canon_os 判据（误报会让
            # SemanticVerifier 要求 canon_os.json 非空而中断新作品生成链）。
            ("canon_os", [r"隐藏.*世界观", r"隐藏.*设定", r"Canon\s*OS", r"canon",
                          r"(记录|登记|写入|补进|加进)[^，。]{0,6}(真相|秘密|伏笔)",
                          r"(真相|秘密|伏笔)[^，。]{0,6}(记录|登记|写入|补进|加进)"]),
            ("character_knowledge", [r"角色认知", r"人物认知", r"主角认知", r"知道什么", r"认知"]),
            ("public_worldview", [r"公开世界观", r"公开.*设定", r"worldviews?\.json", r"世界观"]),
            ("characters", [r"角色", r"人物", r"主角", r"配角"]),
            ("outline", [r"大纲", r"提纲"]),
            ("timeline", [r"时间线", r"时间轴"]),
            ("chapter", [r"下一章", r"第[一二三四五六七八九十百千\d]+章", r"写.*章", r"续写", r"正文"]),
            ("export", [r"导出", r"导出.*小说"]),
        ]
        for asset, patterns in checks:
            if any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns):
                assets.append(asset)
        return _dedupe(assets)

    def _operations(self, text: str, assets: List[str]) -> List[str]:
        operations: List[str] = []
        if any(word in text for word in ["删除", "移除", "清空"]):
            operations.append("delete")
        if any(word in text for word in ["重新生成", "重写", "重做", "覆盖"]):
            operations.append("regenerate")
        if any(word in text for word in ["补充", "补进", "加入", "添加", "完善", "写入"]):
            operations.append("append")
        if any(word in text for word in ["修改", "改成", "调整", "更新"]):
            operations.append("update")
        if "delete" not in operations and ("chapter" in assets or any(word in text for word in ["写", "续写", "正文"])):
            operations.append("write")
        if "export" in assets:
            operations.append("export")
        return _dedupe(operations or ["query"])

    def _constraints(self, text: str, assets: List[str]) -> List[str]:
        constraints: List[str] = []
        if self._forbids_public_worldview_change(text):
            constraints.append("public_worldview_readonly")
        if "只" in text and "canon_os" in assets:
            constraints.append("limit_changes_to_requested_assets")
        if any(word in text for word in ["不要泄露", "不能提前揭露", "禁止揭露"]):
            constraints.append("no_early_truth_reveal")
        return _dedupe(constraints)

    def _forbidden_actions(self, text: str, assets: List[str]) -> List[str]:
        forbidden: List[str] = []
        if self._forbids_public_worldview_change(text):
            forbidden.append("modify_public_worldview")
        if any(word in text for word in ["不要覆盖", "别覆盖"]):
            forbidden.append("overwrite_existing_assets")
        if any(word in text for word in ["不要重新生成角色", "别重新生成角色"]):
            forbidden.append("regenerate_characters")
        return _dedupe(forbidden)

    def _success_criteria(self, text: str, assets: List[str], operations: List[str]) -> List[str]:
        criteria: List[str] = []
        if "canon_os" in assets:
            criteria.append("隐藏设定写入 Canon OS")
        if "character_knowledge" in assets:
            criteria.append("角色认知按用户要求更新")
        if "public_worldview" in assets and "modify_public_worldview" not in self._forbidden_actions(text, assets):
            criteria.append("公开世界观按用户要求更新")
        if "chapter" in assets and "delete" in operations:
            criteria.append("指定章节删除并保留可恢复备份")
        elif "chapter" in assets:
            criteria.append("章节正文生成并承接当前项目状态")
        if "public_worldview_readonly" in self._constraints(text, assets):
            criteria.append("公开世界观保持不变")
        if "export" in operations:
            criteria.append("完整小说导出成功")
        return _dedupe(criteria or ["回答用户问题"])

    def _goal_type(self, text: str, assets: List[str], operations: List[str]) -> str:
        if any(word in text for word in ["为什么", "哪里", "不对", "失败", "原因"]):
            return "diagnose"
        if "export" in operations:
            return "export"
        if "delete" in operations:
            return "manage"
        if "chapter" in assets:
            return "write"
        if any(op in operations for op in ["append", "update", "regenerate", "delete"]):
            return "update" if assets else "manage"
        if any(asset in assets for asset in ["public_worldview", "characters", "outline", "timeline"]):
            return "create"
        return "query"

    def _risk_level(
        self,
        text: str,
        assets: List[str],
        operations: List[str],
        forbidden_actions: List[str],
    ) -> str:
        if any(op in operations for op in ["delete"]) or any(word in text for word in ["清空", "覆盖全部"]):
            return "high"
        if "regenerate" in operations and any(asset in assets for asset in ["public_worldview", "characters", "outline", "timeline", "canon_os"]):
            return "high"
        if forbidden_actions:
            return "medium"
        if len(assets) >= 3:
            return "medium"
        return "low"

    def _rule_confidence(self, assets: List[str], operations: List[str]) -> float:
        if assets and operations:
            return 0.82
        if assets:
            return 0.7
        return 0.0

    def _forbids_public_worldview_change(self, text: str) -> bool:
        patterns = [
            r"(不要|别|禁止|不能|无需|不用).{0,8}(动|改|修改|重新生成|覆盖).{0,8}(公开世界观|世界观)",
            r"(公开世界观|worldviews?\.json).{0,8}(不要|别|禁止|不能).{0,8}(动|改|修改|覆盖)",
            r"只.{0,12}(隐藏设定|隐藏世界观|Canon\s*OS|canon).{0,12}(不要|别|禁止|不能)?.{0,8}(公开世界观|世界观)",
        ]
        return any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)

    def _normalize_asset(self, asset: Any) -> str:
        mapping = {
            "worldview": "public_worldview",
            "canon_os": "canon_os",
            "characters": "characters",
            "character": "characters",
            "chapter": "chapter",
            "outline": "outline",
            "timeline": "timeline",
            "quality": "quality",
        }
        return mapping.get(str(asset or ""), "")


def _dedupe(items: List[str]) -> List[str]:
    seen = set()
    result = []
    for item in items:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result
