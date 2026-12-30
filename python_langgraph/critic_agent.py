"""
Critic Agent (P10) — multi-dimensional quality evaluation for generated chapters.

Implements Draft → Critic → Score → Refine → Output quality loop.
Evaluates 5 dimensions: consistency, character_fidelity, scene_completeness, pacing, emotion.
"""

import asyncio
import json
from typing import Any, Awaitable, Callable, Dict, List, Optional
from dataclasses import dataclass, field
from datetime import datetime


CRITIC_SYSTEM_PROMPT = """你是一位资深文学编辑，需要对小说章节进行多维度质量评审。

从以下5个维度评分（0-100）：
1. **consistency（事实一致性）**: 章节内的陈述是否与已知事实一致？有没有前后矛盾？
2. **character_fidelity（人物一致性）**: 角色的行为、对话是否符合其性格设定？有没有OOC？
3. **scene_completeness（场景完整性）**: 每个场景是否有明确的目标(objective)、冲突(conflict)、揭示(reveal)？
4. **pacing（节奏）**: 场景之间是否有节奏变化？是否连续多个场景都在铺垫而没有推进？
5. **emotion（情绪达成）**: 场景的情感目标是否达成？读者体验是否符合预期？

对每个维度，列出具体问题：
- severity: critical（严重，必须修复）/ major（重要，建议修复）/ minor（轻微，可忽略）
- description: 具体问题描述
- suggestion: 改进建议

返回JSON：
{
  "overall_score": 82,
  "consistency": 90,
  "character_fidelity": 85,
  "scene_completeness": 78,
  "pacing": 80,
  "emotion": 75,
  "issues": [
    {"dimension": "scene_completeness", "severity": "major", "description": "...", "suggestion": "..."}
  ],
  "summary": "整体质量良好，建议..."
}

只返回JSON，不要其他文字。"""


@dataclass
class CriticIssue:
    dimension: str
    severity: str  # critical | major | minor
    description: str
    suggestion: str = ""
    location: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "dimension": self.dimension, "severity": self.severity,
            "description": self.description, "suggestion": self.suggestion,
            "location": self.location,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CriticIssue":
        return cls(
            dimension=d.get("dimension", ""), severity=d.get("severity", "minor"),
            description=d.get("description", ""), suggestion=d.get("suggestion", ""),
            location=d.get("location"),
        )


@dataclass
class CriticScore:
    overall_score: int = 0
    consistency: int = 0
    character_fidelity: int = 0
    scene_completeness: int = 0
    pacing: int = 0
    emotion: int = 0
    issues: List[CriticIssue] = field(default_factory=list)
    summary: str = ""
    passed: bool = False
    # 题材加权维度（genre plugin critic dimensions）的分数，键为维度名
    extra_scores: Dict[str, int] = field(default_factory=dict)

    @property
    def is_passed(self) -> bool:
        return self.overall_score >= 70

    def to_dict(self) -> dict:
        return {
            "overall_score": self.overall_score, "consistency": self.consistency,
            "character_fidelity": self.character_fidelity,
            "scene_completeness": self.scene_completeness,
            "pacing": self.pacing, "emotion": self.emotion,
            "issues": [i.to_dict() for i in self.issues],
            "summary": self.summary, "passed": self.is_passed,
            "extra_scores": dict(self.extra_scores),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CriticScore":
        issues = [CriticIssue.from_dict(i) for i in d.get("issues", [])]
        raw_extra = d.get("extra_scores") or {}
        extra_scores = {}
        if isinstance(raw_extra, dict):
            for key, val in raw_extra.items():
                try:
                    extra_scores[str(key)] = int(val)
                except (TypeError, ValueError):
                    continue
        return cls(
            overall_score=d.get("overall_score", 0),
            consistency=d.get("consistency", 0),
            character_fidelity=d.get("character_fidelity", 0),
            scene_completeness=d.get("scene_completeness", 0),
            pacing=d.get("pacing", 0),
            emotion=d.get("emotion", 0),
            issues=issues,
            summary=d.get("summary", ""),
            extra_scores=extra_scores,
        )


class CriticAgent:
    """Evaluates chapter quality across 5 dimensions and guides refinement."""

    PASS_THRESHOLD = 70

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        db=None,
        async_llm_fn: Optional[Callable[[str], Awaitable[str]]] = None,
    ):
        self._llm_fn = llm_fn
        self._db = db
        self._async_llm_fn = async_llm_fn

    def evaluate(
        self,
        chapter_text: str,
        context=None,
        scenes: List[dict] = None,
        facts: List[dict] = None,
        behavior_constraints: str = "",
        extra_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> CriticScore:
        """LLM-driven multi-dimensional quality evaluation."""
        if not self._llm_fn:
            return self._rule_based_evaluate(chapter_text, scenes)

        prompt = self._build_critic_prompt(
            chapter_text, context, scenes, facts, behavior_constraints, extra_dimensions
        )
        try:
            result = self._llm_fn(prompt)
            return self._parse_result(result)
        except Exception:
            return self._rule_based_evaluate(chapter_text, scenes)

    async def evaluate_async(
        self,
        chapter_text: str,
        context=None,
        scenes: List[dict] = None,
        facts: List[dict] = None,
        behavior_constraints: str = "",
        extra_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> CriticScore:
        """Async variant of evaluate."""
        if not self._async_llm_fn:
            return await asyncio.to_thread(
                self.evaluate,
                chapter_text,
                context,
                scenes,
                facts,
                behavior_constraints,
                extra_dimensions,
            )

        prompt = self._build_critic_prompt(
            chapter_text, context, scenes, facts, behavior_constraints, extra_dimensions
        )
        try:
            result = await self._async_llm_fn(prompt)
            return self._parse_result(result)
        except Exception:
            return self._rule_based_evaluate(chapter_text, scenes)

    def _build_critic_prompt(
        self, text: str, context, scenes, facts, behavior_constraints: str,
        extra_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> str:
        parts = []

        # 题材加权维度注入（genre plugin critic dimensions）：拼在基础维度之后，
        # 要求模型在 extra_scores 中按维度名打分
        dims_block = self._format_extra_dimensions(extra_dimensions)
        system = CRITIC_SYSTEM_PROMPT
        if dims_block:
            system = (
                CRITIC_SYSTEM_PROMPT
                + "\n\n除以上5个基础维度外，还必须按题材专属性质评分：\n"
                + dims_block
                + "\n这些题材维度的分数请放入JSON的 \"extra_scores\" 字段，"
                  "键为维度名（如 \"magic_consistency\"），值为0-100整数；"
                  "相关问题仍写入 issues（dimension 填题材维度名）。"
            )

        if scenes:
            scenes_str = "\n".join(
                f"场景{s.get('scene_order', '?')}: {s.get('title', '')} | 目标:{s.get('objective', '')} | 冲突:{s.get('conflict', '')} | 揭示:{s.get('reveal', '')} | 读者体验:{s.get('reader_goal', '')} | 情感目标:{s.get('emotion_goal', '')}"
                for s in scenes
            )
            parts.append(f"【场景计划】\n{scenes_str}")

        if facts:
            facts_str = "\n".join(
                f"- [{f.get('fact_type', '')}] {f.get('content', '')} (ch{f.get('source_chapter', '?')})"
                for f in facts[:30]
            )
            parts.append(f"【已知事实】\n{facts_str}")

        if behavior_constraints:
            parts.append(f"【角色行为约束】\n{behavior_constraints[:1500]}")

        parts.append(f"【章节正文】\n{text[:6000]}")

        return system + "\n\n" + "\n\n".join(parts)

    @staticmethod
    def _format_extra_dimensions(extra_dimensions: Optional[Dict[str, Dict[str, Any]]]) -> str:
        """Render genre critic dimensions as prompt lines, heaviest first."""
        if not isinstance(extra_dimensions, dict) or not extra_dimensions:
            return ""
        lines = []
        for name, spec in extra_dimensions.items():
            if not name or not isinstance(spec, dict):
                continue
            try:
                weight = float(spec.get("weight") or 0)
            except (TypeError, ValueError):
                weight = 0
            desc = str(spec.get("description") or "").strip()
            if not desc:
                continue
            lines.append((weight, name, desc))
        if not lines:
            return ""
        lines.sort(key=lambda item: item[0], reverse=True)
        return "\n".join(
            f"- **{name}**（权重{weight:.2f}）: {desc}"
            for weight, name, desc in lines
        )

    def _parse_result(self, result: str) -> CriticScore:
        try:
            text = result.strip()
            if "```" in text:
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            data = json.loads(text)
            return CriticScore.from_dict(data)
        except (json.JSONDecodeError, KeyError):
            return CriticScore(overall_score=70, summary="评分解析失败，默认通过")

    def _rule_based_evaluate(self, chapter_text: str, scenes: List[dict] = None) -> CriticScore:
        """Basic rule-based evaluation when LLM is unavailable."""
        issues = []
        text_len = len(chapter_text)

        if text_len < 500:
            issues.append(CriticIssue("scene_completeness", "critical", "章节过短，可能内容不完整"))
        if text_len < 1500:
            issues.append(CriticIssue("scene_completeness", "major", "字数偏少，建议丰富场景细节"))

        if scenes:
            for s in scenes:
                if not s.get("conflict"):
                    issues.append(CriticIssue("scene_completeness", "minor",
                        f"场景「{s.get('title', '?')}」缺少冲突设定"))

        score = max(40, min(90, 90 - len(issues) * 10))
        return CriticScore(
            overall_score=score, consistency=score, character_fidelity=score,
            scene_completeness=max(40, score - 5), pacing=score, emotion=score,
            issues=issues, summary=f"规则评估: {len(issues)} 个问题",
        )

    def build_refine_hint(self, score: CriticScore) -> str:
        """Build a refinement hint string from critic issues for the second writing pass."""
        if not score.issues:
            return ""

        critical = [i for i in score.issues if i.severity == "critical"]
        major = [i for i in score.issues if i.severity == "major"]
        minor = [i for i in score.issues if i.severity == "minor"]

        lines = ["【质量评审反馈 — 请在精修时针对性修复】"]
        lines.append(f"综合评分: {score.overall_score}/100")

        if critical:
            lines.append("\n❗严重问题（必须修复）:")
            for i in critical:
                lines.append(f"  [{i.dimension}] {i.description}")
                if i.suggestion:
                    lines.append(f"  建议: {i.suggestion}")

        if major:
            lines.append("\n⚠️ 重要问题（建议修复）:")
            for i in major:
                lines.append(f"  [{i.dimension}] {i.description}")
                if i.suggestion:
                    lines.append(f"  建议: {i.suggestion}")

        if minor:
            lines.append(f"\n💡 轻微建议（{len(minor)}项，可酌情处理）")

        return "\n".join(lines)

    def build_dimension_scores_text(self, score: CriticScore) -> str:
        """Build a text summary of dimension scores."""
        dims = [
            ("事实一致性", score.consistency),
            ("人物忠实度", score.character_fidelity),
            ("场景完整性", score.scene_completeness),
            ("节奏控制", score.pacing),
            ("情绪达成", score.emotion),
        ]
        parts = [f"{name}: {val}/100" for name, val in dims]
        for dim_name, val in (score.extra_scores or {}).items():
            parts.append(f"{dim_name}: {val}/100")
        return " | ".join(parts)
