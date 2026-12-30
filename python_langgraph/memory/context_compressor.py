"""
ContextCompressor — P10 of Story Engine v6.
Three-tier compression for million-word context management:
  1. Episode Summary — every ~10 chapters
  2. Arc Summary — per arc, cross-volume tracking
  3. Story Bible — permanent core settings never lost
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class EpisodeSummary:
    """10-chapter compressed summary."""
    episode_id: str
    chapter_range: tuple
    key_events: List[str] = field(default_factory=list)
    character_changes: Dict[str, str] = field(default_factory=dict)
    summary_text: str = ""

    def to_prompt_block(self) -> str:
        lines = [f"【卷 {self.episode_id} 概要 (第{self.chapter_range[0]}-{self.chapter_range[1]}章)】"]
        lines.append(self.summary_text)
        return "\n".join(lines)


@dataclass
class ArcSummary:
    """Per-arc compressed summary across volumes."""
    arc_id: str
    arc_title: str = ""
    current_state: str = ""
    milestones: List[str] = field(default_factory=list)
    compressed_text: str = ""

    def to_prompt_block(self) -> str:
        lines = [f"【弧线: {self.arc_title or self.arc_id} — {self.current_state}】"]
        if self.milestones:
            lines.append("里程碑: " + " → ".join(self.milestones))
        if self.compressed_text:
            lines.append(self.compressed_text)
        return "\n".join(lines)


@dataclass
class StoryBible:
    """Permanent core settings — never lost across the entire novel."""
    work_id: str
    character_profiles: Dict[str, str] = field(default_factory=dict)
    world_rules: List[str] = field(default_factory=list)
    key_locations: Dict[str, str] = field(default_factory=dict)
    timeline: str = ""
    critical_secrets: List[str] = field(default_factory=list)

    def to_prompt_block(self) -> str:
        lines = ["【故事圣经 — 核心设定】"]
        if self.world_rules:
            lines.append("世界观规则:")
            for r in self.world_rules:
                lines.append(f"  - {r}")
        if self.character_profiles:
            lines.append("核心角色:")
            for name, profile in self.character_profiles.items():
                lines.append(f"  - {name}: {profile[:150]}")
        if self.key_locations:
            lines.append("关键地点:")
            for name, desc in self.key_locations.items():
                lines.append(f"  - {name}: {desc[:100]}")
        if self.timeline:
            lines.append(f"时间线: {self.timeline[:300]}")
        if self.critical_secrets:
            lines.append("核心秘密:")
            for s in self.critical_secrets:
                lines.append(f"  - {s[:150]}")
        return "\n".join(lines)


class ContextCompressor:
    """
    Three-tier context compression engine.

    Usage:
        compressor = ContextCompressor(db=db, llm_fn=complete)
        episode = compressor.compress_episode(chapters, ids)
        arc = compressor.compress_arc(arc_id, chapters)
        bible = compressor.build_story_bible(work_id)
        ctx = compressor.get_context(chapter_id, recent_chapters_text=...)
    """

    def __init__(self, db=None, llm_fn=None):
        self.db = db
        self.llm_fn = llm_fn
        self._episodes: Dict[str, EpisodeSummary] = {}
        self._arc_summaries: Dict[str, ArcSummary] = {}
        self._bible: Optional[StoryBible] = None

    # ================================================================
    # Compression
    # ================================================================

    def compress_episode(self, chapters: List[str],
                         chapter_ids: List[int]) -> EpisodeSummary:
        """Compress ~10 chapters into an EpisodeSummary."""
        episode_id = f"EP{chapter_ids[0] // 10 + 1}"
        ch_range = (chapter_ids[0], chapter_ids[-1])

        if self.llm_fn and chapters:
            return self._compress_episode_with_llm(episode_id, ch_range, chapters)
        return self._compress_episode_rule_based(episode_id, ch_range, chapters, chapter_ids)

    def _compress_episode_rule_based(self, episode_id: str, ch_range: tuple,
                                     chapters: List[str],
                                     chapter_ids: List[int]) -> EpisodeSummary:
        snippets = []
        for i, ch in enumerate(chapters):
            if not ch:
                continue
            sentences = ch.replace("\n", " ").split("。")[:2]
            snippets.append(f"第{chapter_ids[i]}章: {'。'.join(sentences)}。")
        summary = " ".join(snippets)[:500]

        ep = EpisodeSummary(
            episode_id=episode_id, chapter_range=ch_range, summary_text=summary,
        )
        self._episodes[episode_id] = ep
        return ep

    def compress_arc(self, arc_id: str, chapters: List[str],
                     arc_title: str = "") -> ArcSummary:
        """Compress an arc's progress across chapters."""
        if self.llm_fn and chapters:
            return self._compress_arc_with_llm(arc_id, arc_title, chapters)

        summary = ArcSummary(
            arc_id=arc_id, arc_title=arc_title, current_state="active",
            compressed_text=chapters[-1][:300] if chapters else "",
        )
        self._arc_summaries[arc_id] = summary
        return summary

    def build_story_bible(self, work_id: str) -> StoryBible:
        """Build or return cached Story Bible from database."""
        if self._bible and self._bible.work_id == work_id:
            return self._bible

        bible = StoryBible(work_id=work_id)

        if self.db:
            try:
                conn = self.db.get_conn()
                rows = conn.execute(
                    "SELECT category, description FROM world_rules WHERE work_id=?",
                    (work_id,),
                ).fetchall()
                for r in rows:
                    bible.world_rules.append(f"{r['category']}: {r['description']}")

                rows = conn.execute(
                    "SELECT name, role, personality FROM roles WHERE work_id=?",
                    (work_id,),
                ).fetchall()
                for r in rows:
                    bible.character_profiles[r["name"]] = (
                        f"{r.get('role','')}: {r.get('personality','')[:100]}"
                    )

                rows = conn.execute(
                    "SELECT category, description FROM world_rules WHERE work_id=? AND category='location'",
                    (work_id,),
                ).fetchall()
                for r in rows:
                    bible.key_locations[r["category"]] = r["description"]
            except Exception:
                pass

        self._bible = bible
        return bible

    # ================================================================
    # Context assembly
    # ================================================================

    def get_context(self, chapter_id: int,
                    recent_chapters_text: str = "",
                    active_arc_ids: Optional[List[str]] = None) -> str:
        """
        Assemble three-tier context:
        L1: Recent 3 chapters (full text) → L2: Episode + Arc summaries → L3: Story Bible
        """
        parts = []

        if recent_chapters_text:
            parts.append("【最近章节 — 全文】")
            parts.append(recent_chapters_text[:6000])
            parts.append("")

        if self._episodes:
            parts.append("【卷概要】")
            for ep in sorted(self._episodes.values(),
                             key=lambda e: e.chapter_range[0])[-3:]:
                parts.append(ep.to_prompt_block())
            parts.append("")

        arc_ids = active_arc_ids or []
        relevant = [a for aid, a in self._arc_summaries.items() if aid in arc_ids]
        if not relevant:
            relevant = list(self._arc_summaries.values())[-5:]
        if relevant:
            parts.append("【弧线概要】")
            for a in relevant:
                parts.append(a.to_prompt_block())
            parts.append("")

        if self._bible:
            parts.append(self._bible.to_prompt_block())
            parts.append("")

        return "\n\n".join(parts)

    def update_arc_summary(self, arc_id: str, chapter_text: str,
                           current_state: str = "", milestone: str = "") -> ArcSummary:
        """Incrementally update an arc summary."""
        existing = self._arc_summaries.get(arc_id)
        if existing:
            existing.compressed_text = (
                f"{existing.compressed_text}\n{chapter_text[:200]}"
            )[:500]
            if current_state:
                existing.current_state = current_state
            if milestone:
                existing.milestones.append(milestone)
            return existing
        return ArcSummary(arc_id=arc_id, compressed_text=chapter_text[:300])

    # ================================================================
    # LLM-based compression
    # ================================================================

    def _compress_episode_with_llm(self, episode_id: str,
                                   ch_range: tuple,
                                   chapters: List[str]) -> EpisodeSummary:
        system = "你是故事概要专家。将多章内容压缩为卷级摘要，保留关键事件和角色变化。"
        combined = "\n\n".join(
            f"=== 第{i+ch_range[0]}章 ===\n{c[:2000]}" for i, c in enumerate(chapters) if c
        )
        user = f"""将以下章节内容压缩为卷概要（约500字），列出关键事件和角色重要变化：

{combined[:8000]}

返回JSON：
{{"key_events": ["事件"], "character_changes": {{"角色": "变化"}}, "summary_text": "概要500字"}}"""

        try:
            response = self.llm_fn(system, user)
            from ..core.json_utils import extract_json
            data = extract_json(response)
            if isinstance(data, dict):
                ep = EpisodeSummary(
                    episode_id=episode_id, chapter_range=ch_range,
                    key_events=data.get("key_events", []),
                    character_changes=data.get("character_changes", {}),
                    summary_text=data.get("summary_text", "")[:500],
                )
                self._episodes[episode_id] = ep
                return ep
        except Exception:
            pass

        # 兜底必须直落规则摘要——回调 compress_episode 会因 llm_fn 仍在
        # 而重进本函数，LLM 秒败（如 403 配额）时无限互递归直至爆栈
        # （test12 ch10 实测 maximum recursion depth exceeded）
        ids = list(range(ch_range[0], ch_range[1] + 1))
        return self._compress_episode_rule_based(episode_id, ch_range, chapters, ids)

    def _compress_arc_with_llm(self, arc_id: str, arc_title: str,
                               chapters: List[str]) -> ArcSummary:
        system = "你是故事弧线追踪专家。跨章节追踪一条弧线的发展。"
        combined = "\n\n".join(c[:1500] for c in chapters if c)
        user = f"""追踪弧线 "{arc_title or arc_id}" 的发展：

{combined[:6000]}

返回JSON：
{{"current_state": "当前状态", "milestones": ["里程碑"], "compressed_text": "弧线描述300字"}}"""

        try:
            response = self.llm_fn(system, user)
            from ..core.json_utils import extract_json
            data = extract_json(response)
            if isinstance(data, dict):
                summary = ArcSummary(
                    arc_id=arc_id, arc_title=arc_title,
                    current_state=data.get("current_state", ""),
                    milestones=data.get("milestones", []),
                    compressed_text=data.get("compressed_text", "")[:300],
                )
                self._arc_summaries[arc_id] = summary
                return summary
        except Exception:
            pass

        return ArcSummary(arc_id=arc_id, arc_title=arc_title,
                          compressed_text=chapters[-1][:300] if chapters else "")


