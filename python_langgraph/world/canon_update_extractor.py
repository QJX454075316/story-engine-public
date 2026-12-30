"""Chapter text to Canon OS state update extractors.

This module defines the boundary between generated prose and Canon OS state
mutation.  The default implementation is deterministic and delegates to the
existing CanonOS rule matcher, while leaving room for a future LLM-assisted
extractor without changing the chapter pipeline.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Iterable, Mapping, Optional


class CanonUpdateExtractor:
    """Base interface for extracting Canon OS updates from chapter text."""

    name = "base_canon_update_extractor"
    mode = "base"

    def extract(
        self,
        canon: Any,
        chapter: int,
        text: str,
        character_names: Optional[Iterable[str]] = None,
        canon_plan: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def _with_metadata(
        self,
        update: Optional[Mapping[str, Any]],
        canon_plan: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        data = dict(update or {})
        data.setdefault("extractor", self.name)
        data.setdefault("extractor_mode", self.mode)
        data.setdefault("canon_plan_seen", bool(canon_plan))
        return data


class RuleCanonUpdateExtractor(CanonUpdateExtractor):
    """Deterministic Canon OS updater backed by CanonOS.mark_from_chapter_text."""

    name = "rule_canon_update_extractor"
    mode = "rule"

    def extract(
        self,
        canon: Any,
        chapter: int,
        text: str,
        character_names: Optional[Iterable[str]] = None,
        canon_plan: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not hasattr(canon, "mark_from_chapter_text"):
            return self._with_metadata(
                {
                    "chapter": chapter,
                    "revealed_nodes": [],
                    "disclosed_nodes": [],
                    "paid_off_clues": [],
                    "paid_off_setups": [],
                    "reinforced_clues": [],
                    "reader_knowledge_delta": [],
                    "character_knowledge_delta": [],
                    "resolved_reader_questions": [],
                    "leak_issues": ["CanonOS does not support mark_from_chapter_text"],
                    "canon_score": 0,
                    "evidence": {},
                },
                canon_plan,
            )
        update = canon.mark_from_chapter_text(chapter, text or "", character_names or [])
        # F2: 本章新揭示事实入账（revelations），命中旧账的记 repeated
        try:
            from .canon_revelations import extract_and_register_revelations

            revelation_update = extract_and_register_revelations(
                canon, chapter, text or "", character_names or []
            )
            update["revelations"] = revelation_update.get("revelations", [])
            update["repeated_revelations"] = revelation_update.get("repeated", [])
        except Exception as exc:
            update.setdefault("leak_issues", []).append(f"revelation_extract_failed: {exc}")
        return self._with_metadata(update, canon_plan)


class LLMCanonUpdateExtractor(CanonUpdateExtractor):
    """Rule-first extractor with LLM-assisted supplemental Canon updates."""

    name = "llm_canon_update_extractor"
    mode = "llm_plus_rule"

    def __init__(
        self,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        baseline: Optional[CanonUpdateExtractor] = None,
        confidence_threshold: float = 0.68,
        max_text_chars: int = 6000,
    ) -> None:
        self.llm_fn = llm_fn
        self.baseline = baseline or RuleCanonUpdateExtractor()
        self.confidence_threshold = confidence_threshold
        self.max_text_chars = max_text_chars

    def extract(
        self,
        canon: Any,
        chapter: int,
        text: str,
        character_names: Optional[Iterable[str]] = None,
        canon_plan: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        characters = [str(name) for name in (character_names or []) if str(name).strip()]
        plan = dict(canon_plan or {})
        update = self.baseline.extract(canon, chapter, text or "", characters, plan)
        update["extractor"] = self.name
        update["extractor_mode"] = self.mode
        update["baseline_extractor"] = getattr(self.baseline, "name", self.baseline.__class__.__name__)
        update.setdefault("llm_applied_counts", {})
        update.setdefault("llm_notes", [])
        update.setdefault("llm_errors", [])

        if not self.llm_fn or not text:
            update["llm_skipped"] = "missing_llm_fn_or_text"
            return self._with_metadata(update, plan)

        try:
            raw = self.llm_fn(*self._build_prompt(canon, chapter, text, characters, plan))
            from ..core.json_utils import extract_json

            parsed = extract_json(raw or "")
            if not isinstance(parsed, dict):
                update["llm_errors"].append("LLM did not return a JSON object")
                return self._with_metadata(update, plan)
            self._apply_llm_result(canon, chapter, parsed, characters, plan, update)
            update["llm_raw_keys"] = list(parsed.keys())
        except Exception as exc:
            update["llm_errors"].append(str(exc))
        return self._with_metadata(update, plan)

    def _build_prompt(
        self,
        canon: Any,
        chapter: int,
        text: str,
        character_names: list,
        canon_plan: Mapping[str, Any],
    ) -> tuple:
        snapshot = {
            "chapter": chapter,
            "characters": character_names,
            "allowed_reveals": canon_plan.get("allowed_reveals", []),
            "reinforce_clues": canon_plan.get("reinforce_clues", []),
            "reader_question_focus": canon_plan.get("reader_question_focus", []),
            "forbidden_truths": canon_plan.get("forbidden_truths", []),
            "active_node_ids": [
                node.id for node in canon.due_nodes(chapter) + canon.overdue_nodes(chapter)
            ],
            "active_task_ids": [
                task.id for task in canon.due_tasks(chapter) + canon.overdue_tasks(chapter)
            ],
        }
        system = (
            "你是 Canon OS 章节后处理抽取器。"
            "只判断本章正文已经让读者或角色知道了什么。"
            "不得创造新的 canon_id/task_id/question_id，只能使用输入中的 ID。"
            "严格返回 JSON 对象，不要解释。"
        )
        user = f"""请从章节正文中抽取 Canon OS 状态变化。

【候选 Canon 计划】
{json.dumps(snapshot, ensure_ascii=False)[:5000]}

【章节正文】
{(text or "")[:self.max_text_chars]}

返回 JSON：
{{
  "revealed_nodes": [
    {{"canon_id": "来自 allowed_reveals 或 active_node_ids", "evidence": "正文证据", "summary": "读者知道了什么", "confidence": 0.0}}
  ],
  "paid_off_clues": [
    {{"task_id": "来自 reinforce_clues 或 active_task_ids", "evidence": "正文证据", "confidence": 0.0}}
  ],
  "reinforced_clues": [
    {{"task_id": "来自 reinforce_clues 或 active_task_ids", "evidence": "正文证据", "confidence": 0.0}}
  ],
  "resolved_reader_questions": [
    {{"question_id": "来自 reader_question_focus", "answer_summary": "答案摘要", "evidence": "正文证据", "confidence": 0.0}}
  ],
  "reader_knowledge_delta": [
    {{"canon_id": "候选节点ID", "known_progress": 0, "known_summary": "读者认知", "certainty": 0, "belief_status": "partial", "confidence": 0.0}}
  ],
  "character_knowledge_delta": [
    {{"canon_id": "候选节点ID", "holder_id": "角色名", "known_progress": 0, "known_summary": "角色认知或误解", "certainty": 0, "belief_status": "partial/mistaken/accurate", "confidence": 0.0}}
  ],
  "notes": []
}}

要求：confidence 低于 0.68 的不要输出；禁止提前明说项如果正文只是擦边暗示，不要算 revealed_nodes。"""
        return system, user

    def _apply_llm_result(
        self,
        canon: Any,
        chapter: int,
        data: Dict[str, Any],
        character_names: list,
        canon_plan: Mapping[str, Any],
        update: Dict[str, Any],
    ) -> None:
        allowed_node_ids = self._allowed_node_ids(canon, chapter, canon_plan)
        allowed_task_ids = self._allowed_task_ids(canon, chapter, canon_plan)
        allowed_question_ids = {
            str(item.get("question_id"))
            for item in canon_plan.get("reader_question_focus", []) or []
            if item.get("question_id")
        }
        forbidden_node_ids = {
            str(item.get("canon_id"))
            for item in canon_plan.get("forbidden_truths", []) or []
            if item.get("canon_id")
        }
        counts = {
            "revealed_nodes": 0,
            "paid_off_clues": 0,
            "reinforced_clues": 0,
            "resolved_reader_questions": 0,
            "reader_knowledge_delta": 0,
            "character_knowledge_delta": 0,
        }
        evidence = update.setdefault("evidence", {})

        for item in self._items(data.get("revealed_nodes")):
            canon_id = str(item.get("canon_id") or "")
            if canon_id not in allowed_node_ids or canon_id in forbidden_node_ids:
                continue
            if not self._confident(item):
                continue
            node = canon.nodes.get(canon_id)
            if not node:
                continue
            node.status = "disclosed"
            node.disclosure_progress = max(node.disclosure_progress, 100.0)
            node.reader_knowledge = max(node.reader_knowledge, 80.0)
            node.updated_at = self._now()
            summary = str(item.get("summary") or node.public_surface or node.title)[:120]
            knowledge = canon.update_knowledge(canon_id, "reader", "reader", node.reader_knowledge, summary, 70.0, chapter, "partial")
            self._append_unique(update, "revealed_nodes", canon_id)
            self._append_unique(update, "disclosed_nodes", canon_id)
            self._append_dict_unique(update, "reader_knowledge_delta", knowledge.to_dict(), ("canon_id", "holder_type", "holder_id"))
            evidence.setdefault("revealed_nodes", []).append(self._evidence("canon_id", canon_id, item))
            counts["revealed_nodes"] += 1

        for item in self._items(data.get("paid_off_clues")):
            task_id = str(item.get("task_id") or "")
            task = canon.setup_tasks.get(task_id)
            if task_id not in allowed_task_ids or not task or not self._confident(item):
                continue
            task.status = "paid_off"
            task.payoff_chapter = chapter
            task.payoff_content = task.content[:160]
            task.updated_at = self._now()
            self._append_unique(update, "paid_off_clues", task_id)
            self._append_unique(update, "paid_off_setups", task_id)
            evidence.setdefault("paid_off_clues", []).append(self._evidence("task_id", task_id, item))
            counts["paid_off_clues"] += 1

        for item in self._items(data.get("reinforced_clues")):
            task_id = str(item.get("task_id") or "")
            task = canon.setup_tasks.get(task_id)
            if task_id not in allowed_task_ids or not task or not self._confident(item):
                continue
            task.status = "reinforced"
            task.updated_at = self._now()
            self._append_unique(update, "reinforced_clues", task_id)
            evidence.setdefault("reinforced_clues", []).append(self._evidence("task_id", task_id, item))
            counts["reinforced_clues"] += 1

        for item in self._items(data.get("resolved_reader_questions")):
            question_id = str(item.get("question_id") or "")
            if question_id not in allowed_question_ids or not self._confident(item):
                continue
            if canon.resolve_reader_question(question_id, chapter, str(item.get("answer_summary") or "随本章揭示更新")[:160]):
                self._append_unique(update, "resolved_reader_questions", question_id)
                evidence.setdefault("resolved_reader_questions", []).append(self._evidence("question_id", question_id, item))
                counts["resolved_reader_questions"] += 1

        for item in self._items(data.get("reader_knowledge_delta")):
            canon_id = str(item.get("canon_id") or "")
            if canon_id not in allowed_node_ids or not self._confident(item):
                continue
            knowledge = canon.update_knowledge(
                canon_id,
                "reader",
                "reader",
                self._bounded_float(item.get("known_progress"), 0, 100),
                str(item.get("known_summary") or "")[:160],
                self._bounded_float(item.get("certainty"), 0, 100),
                chapter,
                str(item.get("belief_status") or "partial"),
            )
            self._append_dict_unique(update, "reader_knowledge_delta", knowledge.to_dict(), ("canon_id", "holder_type", "holder_id"))
            evidence.setdefault("reader_knowledge", []).append(self._evidence("canon_id", canon_id, item))
            counts["reader_knowledge_delta"] += 1

        character_set = set(character_names)
        for item in self._items(data.get("character_knowledge_delta")):
            canon_id = str(item.get("canon_id") or "")
            holder_id = str(item.get("holder_id") or "")
            if canon_id not in allowed_node_ids or holder_id not in character_set or not self._confident(item):
                continue
            knowledge = canon.update_knowledge(
                canon_id,
                "character",
                holder_id,
                self._bounded_float(item.get("known_progress"), 0, 100),
                str(item.get("known_summary") or "")[:160],
                self._bounded_float(item.get("certainty"), 0, 100),
                chapter,
                str(item.get("belief_status") or "partial"),
            )
            self._append_dict_unique(update, "character_knowledge_delta", knowledge.to_dict(), ("canon_id", "holder_type", "holder_id"))
            evidence.setdefault("character_knowledge", []).append({
                **self._evidence("canon_id", canon_id, item),
                "holder_id": holder_id,
            })
            counts["character_knowledge_delta"] += 1

        update["llm_applied_counts"] = counts
        notes = data.get("notes") if isinstance(data.get("notes"), list) else []
        update["llm_notes"] = [str(note)[:200] for note in notes[:8]]

    def _allowed_node_ids(self, canon: Any, chapter: int, canon_plan: Mapping[str, Any]) -> set:
        ids = {
            str(item.get("canon_id"))
            for item in canon_plan.get("allowed_reveals", []) or []
            if item.get("canon_id")
        }
        ids.update(node.id for node in canon.due_nodes(chapter) + canon.overdue_nodes(chapter))
        return ids

    def _allowed_task_ids(self, canon: Any, chapter: int, canon_plan: Mapping[str, Any]) -> set:
        ids = {
            str(item.get("task_id"))
            for item in canon_plan.get("reinforce_clues", []) or []
            if item.get("task_id")
        }
        ids.update(task.id for task in canon.due_tasks(chapter) + canon.overdue_tasks(chapter))
        return ids

    def _items(self, value: Any) -> list:
        return value if isinstance(value, list) else []

    def _confident(self, item: Mapping[str, Any]) -> bool:
        return self._bounded_float(item.get("confidence"), 0.0, 1.0) >= self.confidence_threshold

    def _evidence(self, id_key: str, id_value: str, item: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            id_key: id_value,
            "match_type": "llm_semantic",
            "score": self._bounded_float(item.get("confidence"), 0.0, 1.0),
            "snippet": str(item.get("evidence") or "")[:240],
            "summary": str(item.get("summary") or item.get("answer_summary") or item.get("known_summary") or "")[:240],
        }

    def _append_unique(self, data: Dict[str, Any], key: str, value: str) -> None:
        values = data.setdefault(key, [])
        if value not in values:
            values.append(value)

    def _append_dict_unique(self, data: Dict[str, Any], key: str, value: Dict[str, Any], unique_keys: tuple) -> None:
        values = data.setdefault(key, [])
        signature = tuple(value.get(k) for k in unique_keys)
        for existing in values:
            if tuple(existing.get(k) for k in unique_keys) == signature:
                existing.update(value)
                return
        values.append(value)

    def _bounded_float(self, value: Any, low: float, high: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = low
        return max(low, min(high, number))

    def _now(self) -> str:
        from datetime import datetime

        return datetime.now().isoformat()


class HybridCanonUpdateExtractor(CanonUpdateExtractor):
    """Try a primary extractor first, then fall back to the deterministic rules."""

    name = "hybrid_canon_update_extractor"
    mode = "hybrid"

    def __init__(
        self,
        primary: Optional[CanonUpdateExtractor] = None,
        fallback: Optional[CanonUpdateExtractor] = None,
    ) -> None:
        self.primary = primary
        self.fallback = fallback or RuleCanonUpdateExtractor()

    def extract(
        self,
        canon: Any,
        chapter: int,
        text: str,
        character_names: Optional[Iterable[str]] = None,
        canon_plan: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        errors = []
        if self.primary is not None:
            try:
                primary_update = self.primary.extract(canon, chapter, text, character_names, canon_plan)
                data = dict(primary_update or {})
                if data:
                    data.setdefault("extractor", self.name)
                    data.setdefault("extractor_mode", "hybrid_primary")
                    data.setdefault("primary_extractor", getattr(self.primary, "name", self.primary.__class__.__name__))
                    data.setdefault("canon_plan_seen", bool(canon_plan))
                    return data
            except Exception as exc:
                errors.append(str(exc))

        data = self.fallback.extract(canon, chapter, text, character_names, canon_plan)
        data["extractor"] = self.name
        data["extractor_mode"] = "hybrid_fallback"
        data["fallback_extractor"] = getattr(self.fallback, "name", self.fallback.__class__.__name__)
        if errors:
            data["extractor_errors"] = errors
        return data
