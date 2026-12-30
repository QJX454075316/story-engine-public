"""
Fact Memory System (P8) — tracks story facts and character knowledge across chapters.

Prevents long-form information drift and character cognition errors by recording
"who knows what / who doesn't know what" and injecting per-character knowledge
into chapter generation prompts.
"""

import asyncio
import json
import uuid
from typing import Awaitable, Callable, Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime


FACT_TYPES = [
    "CHARACTER_FACT", "LOCATION_FACT", "OBJECT_FACT",
    "EVENT_FACT", "MYSTERY_FACT", "SECRET_FACT",
]

KNOWLEDGE_STATES = ["known", "suspected", "unknown", "forgot"]

FACT_EXTRACT_PROMPT = """你是一个小说事实提取器。从以下章节文本中提取所有客观事实。

对于每个事实，识别:
- fact_type: CHARACTER_FACT(角色事实) / LOCATION_FACT(地点事实) / OBJECT_FACT(物品事实) / EVENT_FACT(事件事实) / MYSTERY_FACT(谜团事实) / SECRET_FACT(秘密事实)
- content: 简洁的事实描述
- confidence: 1.0(确凿) / 0.7(很可能) / 0.5(推测)
- importance: 1-10(重要性)
- visibility: all(所有角色可知) / restricted(部分角色可知) / secret(仅特定角色可知)

对于每个事实，记录哪些角色知道(knows)、怀疑(suspects)、不知道(unknown)。

返回JSON数组:
[{"fact_type": "...", "content": "...", "confidence": 0.9, "importance": 7, "visibility": "restricted", "knowledge": {"known_by": ["林深"], "suspects": ["苏婉清"], "unknown_by": ["王浩"]}}]

只返回JSON数组，不要其他文字。"""


@dataclass
class StoryFact:
    """A verifiable fact about the story world."""
    fact_id: str
    fact_type: str  # one of FACT_TYPES
    content: str
    source_chapter: int
    confidence: float = 1.0
    importance: int = 5
    visibility: str = "all"
    created_at: str = ""

    def to_dict(self) -> dict:
        return {
            "fact_id": self.fact_id, "fact_type": self.fact_type,
            "content": self.content, "source_chapter": self.source_chapter,
            "confidence": self.confidence, "importance": self.importance,
            "visibility": self.visibility,
            "created_at": self.created_at or datetime.now().isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "StoryFact":
        return cls(
            fact_id=d.get("fact_id", ""), fact_type=d.get("fact_type", "EVENT_FACT"),
            content=d.get("content", ""), source_chapter=d.get("source_chapter", 0),
            confidence=d.get("confidence", 1.0), importance=d.get("importance", 5),
            visibility=d.get("visibility", "all"), created_at=d.get("created_at", ""),
        )


@dataclass
class CharacterKnowledge:
    """Records which characters know, suspect, or are unaware of a fact."""
    fact_id: str
    known_by: List[str] = field(default_factory=list)
    suspects: List[str] = field(default_factory=list)
    unknown_by: List[str] = field(default_factory=list)
    forgot_by: List[str] = field(default_factory=list)
    revealed_chapter: Optional[int] = None

    def to_dict(self) -> dict:
        return {
            "fact_id": self.fact_id, "known_by": self.known_by,
            "suspects": self.suspects, "unknown_by": self.unknown_by,
            "forgot_by": self.forgot_by, "revealed_chapter": self.revealed_chapter,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CharacterKnowledge":
        return cls(
            fact_id=d.get("fact_id", ""), known_by=d.get("known_by", []),
            suspects=d.get("suspects", []), unknown_by=d.get("unknown_by", []),
            forgot_by=d.get("forgot_by", []), revealed_chapter=d.get("revealed_chapter"),
        )


class FactMemory:
    """Manages story facts and per-character knowledge across chapters."""

    def __init__(
        self,
        db=None,
        llm_fn: Optional[Callable[[str], str]] = None,
        async_llm_fn: Optional[Callable[[str], Awaitable[str]]] = None,
    ):
        self._db = db
        self._llm_fn = llm_fn
        self._async_llm_fn = async_llm_fn

    def extract_facts(
        self,
        chapter_text: str,
        chapter_id: int,
        character_names: List[str],
    ) -> List[StoryFact]:
        """Extract facts from chapter text using LLM."""
        if not self._llm_fn:
            return self._fallback_extraction(chapter_text, chapter_id, character_names)

        prompt = f"""{FACT_EXTRACT_PROMPT}

出场角色: {", ".join(character_names)}
章节编号: {chapter_id}

章节文本:
{chapter_text[:6000]}
"""
        try:
            result = self._llm_fn(prompt)
            facts = self._parse_facts(result, chapter_id)
            return facts
        except Exception:
            return self._fallback_extraction(chapter_text, chapter_id, character_names)

    async def extract_facts_async(
        self,
        chapter_text: str,
        chapter_id: int,
        character_names: List[str],
    ) -> List[StoryFact]:
        """Async variant of extract_facts."""
        if not self._async_llm_fn:
            return await asyncio.to_thread(
                self.extract_facts,
                chapter_text,
                chapter_id,
                character_names,
            )

        prompt = f"""{FACT_EXTRACT_PROMPT}

出场角色: {", ".join(character_names)}
章节编号: {chapter_id}

章节文本:
{chapter_text[:6000]}
"""
        try:
            result = await self._async_llm_fn(prompt)
            return self._parse_facts(result, chapter_id)
        except Exception:
            return self._fallback_extraction(chapter_text, chapter_id, character_names)

    def _parse_facts(self, result: str, chapter_id: int) -> List[StoryFact]:
        """Parse LLM response into StoryFact list."""
        try:
            text = result.strip()
            if "```" in text:
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            data = json.loads(text)
            if isinstance(data, dict):
                data = [data]
            facts = []
            for item in data:
                fact = StoryFact(
                    fact_id=str(uuid.uuid4()),
                    fact_type=item.get("fact_type", "EVENT_FACT"),
                    content=item.get("content", ""),
                    source_chapter=chapter_id,
                    confidence=item.get("confidence", 1.0),
                    importance=item.get("importance", 5),
                    visibility=item.get("visibility", "all"),
                    created_at=datetime.now().isoformat(),
                )
                facts.append(fact)

                if self._db and "knowledge" in item:
                    k = item["knowledge"]
                    knowledge = CharacterKnowledge(
                        fact_id=fact.fact_id,
                        known_by=k.get("known_by", []),
                        suspects=k.get("suspects", []),
                        unknown_by=k.get("unknown_by", []),
                        revealed_chapter=chapter_id,
                    )
                    self._persist_knowledge(knowledge)

                if self._db:
                    self._db.create_fact(fact.to_dict())

            return facts
        except (json.JSONDecodeError, KeyError):
            return []

    def _fallback_extraction(
        self, chapter_text: str, chapter_id: int, character_names: List[str],
    ) -> List[StoryFact]:
        """Keyword-based fallback when LLM is unavailable."""
        facts = []
        keywords = ["发现", "知道", "得知", "确认", "证实", "存在", "拥有", "位于"]
        for line in chapter_text.split("\n"):
            line = line.strip()
            if not line or len(line) < 10:
                continue
            for kw in keywords:
                if kw in line:
                    fact = StoryFact(
                        fact_id=str(uuid.uuid4()),
                        fact_type="EVENT_FACT",
                        content=line[:200],
                        source_chapter=chapter_id,
                        confidence=0.5,
                        importance=3,
                        created_at=datetime.now().isoformat(),
                    )
                    facts.append(fact)
                    if self._db:
                        self._db.create_fact(fact.to_dict())
                    break
        return facts

    def _persist_knowledge(self, knowledge: CharacterKnowledge) -> None:
        if not self._db:
            return
        for name in knowledge.known_by:
            self._db.upsert_knowledge(knowledge.fact_id, name, "known", knowledge.revealed_chapter)
        for name in knowledge.suspects:
            self._db.upsert_knowledge(knowledge.fact_id, name, "suspected", knowledge.revealed_chapter)
        for name in knowledge.unknown_by:
            self._db.upsert_knowledge(knowledge.fact_id, name, "unknown", knowledge.revealed_chapter)
        for name in knowledge.forgot_by:
            self._db.upsert_knowledge(knowledge.fact_id, name, "forgot", knowledge.revealed_chapter)

    def get_known_facts(self, character_name: str) -> List[dict]:
        if not self._db:
            return []
        return self._db.get_facts_by_character(character_name, "known")

    def get_forgotten_facts(self, character_name: str) -> List[dict]:
        if not self._db:
            return []
        return self._db.get_facts_by_character(character_name, "forgot")

    def build_knowledge_prompt(self, character_name: str) -> str:
        known = self.get_known_facts(character_name)
        forgotten = self.get_forgotten_facts(character_name)

        lines = [f"【{character_name}已知事实】"]
        if known:
            for f in known:
                content = f.get("content", "")
                confidence = f.get("confidence", 1.0)
                if confidence >= 0.7:
                    lines.append(f"- {content}")
                else:
                    lines.append(f"- [推测] {content}")
        else:
            lines.append("（暂无已知事实）")

        if forgotten:
            lines.append(f"\n【{character_name}已遗忘事实 — 不可使用】")
            for f in forgotten:
                lines.append(f"- {f.get('content', '')}")

        return "\n".join(lines)

    def build_all_knowledge_prompt(self, character_names: List[str]) -> str:
        sections = []
        for name in character_names:
            section = self.build_knowledge_prompt(name)
            sections.append(section)
        return "\n\n".join(sections)

    def check_consistency(self, new_fact: StoryFact) -> List[str]:
        conflicts = []
        if not self._db:
            return conflicts
        existing = self._db.get_all_facts()
        for ef in existing:
            if ef.get("fact_id") == new_fact.fact_id:
                continue
            ef_content = ef.get("content", "")
            if _has_contradiction(ef_content, new_fact.content):
                conflicts.append(f"可能矛盾: 已有事实「{ef_content}」vs 新事实「{new_fact.content}」")
        return conflicts


def _has_contradiction(a: str, b: str) -> bool:
    """Lightweight contradiction check using negation keywords."""
    negations = ["不", "没有", "并非", "不是", "从未", "不再"]
    for neg in negations:
        if (neg in a and neg not in b) or (neg in b and neg not in a):
            a_clean = a
            b_clean = b
            for n in negations:
                a_clean = a_clean.replace(n, "")
                b_clean = b_clean.replace(n, "")
            a_chars = set(a_clean)
            b_chars = set(b_clean)
            overlap = len(a_chars & b_chars)
            if overlap > 10:
                return True
    return False
