"""
Analytics Engine — P12 of Story Engine v6.
Provides multi-dimensional story analytics: tension curves, character metrics,
pacing analysis, and health reports for quality monitoring.
"""

from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from collections import Counter
import re


@dataclass
class ChapterMetrics:
    chapter_id: int
    word_count: int = 0
    dialogue_ratio: float = 0.0
    description_ratio: float = 0.0
    action_ratio: float = 0.0
    character_appearances: Dict[str, int] = field(default_factory=dict)
    tension_scores: List[float] = field(default_factory=list)
    emotion_markers: Dict[str, int] = field(default_factory=dict)
    pacing_score: float = 0.0


@dataclass
class StoryAnalytics:
    work_id: str
    total_chapters: int = 0
    total_words: int = 0
    avg_words_per_chapter: float = 0.0
    tension_curve: List[Tuple[int, float]] = field(default_factory=list)
    character_appearance_trends: Dict[str, List[int]] = field(default_factory=dict)
    dialogue_trend: List[float] = field(default_factory=list)
    pacing_trend: List[float] = field(default_factory=list)
    suspense_health: float = 1.0
    genre_consistency: float = 1.0
    warnings: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)


class AnalyticsEngine:
    """Computes multi-dimensional analytics on story chapters."""

    def analyze_chapter(self, text: str, chapter_id: int,
                        characters: Optional[List[str]] = None) -> ChapterMetrics:
        """Compute metrics for a single chapter."""
        metrics = ChapterMetrics(chapter_id=chapter_id)
        if not text:
            return metrics

        metrics.word_count = len(text)

        # Dialogue ratio
        quote_chars = len(re.findall(r'["“”‘’「」『』]', text))
        total_chars = max(len(text), 1)
        metrics.dialogue_ratio = min(1.0, quote_chars / total_chars * 4)

        # Description ratio (descriptive particles)
        desc_count = len(re.findall(r'[的地着了过在从]', text))
        metrics.description_ratio = min(1.0, desc_count / total_chars * 3)

        # Action ratio (verb indicators)
        action_count = len(re.findall(r'[打走跑飞击刺挥劈踢踏跃冲杀斩]', text))
        metrics.action_ratio = min(1.0, action_count / max(total_chars, 1) * 5)

        # Character appearances
        if characters:
            for name in characters:
                count = text.count(name)
                if count > 0:
                    metrics.character_appearances[name] = count

        # Tension estimation (heuristic: dialogue density + action density + short sentences)
        sentences = [s.strip() for s in re.split(r'[。！？]', text) if s.strip()]
        short_ratio = sum(1 for s in sentences if len(s) < 20) / max(len(sentences), 1)
        metrics.tension_scores = [min(1.0, metrics.dialogue_ratio * 0.3 + metrics.action_ratio * 0.4 + short_ratio * 0.3)]

        # Emotion markers
        emotion_words = ["怒", "喜", "哀", "惧", "惊", "忧", "恨", "爱", "悲", "痛", "笑", "哭", "泪",
                         "激动", "紧张", "恐惧", "悲伤", "狂喜", "绝望", "愤怒", "焦虑"]
        for ew in emotion_words:
            c = text.count(ew)
            if c > 0:
                metrics.emotion_markers[ew] = c

        # Pacing: ratio of short sentences + dialogue density
        metrics.pacing_score = min(1.0, short_ratio * 0.5 + metrics.dialogue_ratio * 0.3 + metrics.action_ratio * 0.2)

        return metrics

    def compute_story_analytics(self, work_id: str,
                                 chapters: List[Tuple[int, str]],
                                 characters: Optional[List[str]] = None) -> StoryAnalytics:
        """Compute aggregate analytics across all chapters."""
        analytics = StoryAnalytics(work_id=work_id)
        if not chapters:
            return analytics

        analytics.total_chapters = len(chapters)
        all_metrics = []

        for chap_id, text in chapters:
            m = self.analyze_chapter(text, chap_id, characters)
            all_metrics.append(m)
            analytics.total_words += m.word_count
            analytics.tension_curve.append((chap_id, m.tension_scores[0] if m.tension_scores else 0.0))
            analytics.dialogue_trend.append(m.dialogue_ratio)
            analytics.pacing_trend.append(m.pacing_score)

        analytics.avg_words_per_chapter = analytics.total_words / max(analytics.total_chapters, 1)

        # Character appearance trends
        if characters:
            for name in characters:
                analytics.character_appearance_trends[name] = []
                for m in all_metrics:
                    analytics.character_appearance_trends[name].append(
                        m.character_appearances.get(name, 0)
                    )

        # Check for issues
        analytics.warnings = self._detect_warnings(all_metrics, analytics)
        analytics.recommendations = self._generate_recommendations(analytics)
        analytics.suspense_health = self._compute_suspense_health(analytics)
        analytics.genre_consistency = self._compute_genre_consistency(all_metrics)

        return analytics

    def _detect_warnings(self, metrics: List[ChapterMetrics],
                          analytics: StoryAnalytics) -> List[str]:
        warnings = []

        # Tension stagnation
        tensions = [t for _, t in analytics.tension_curve]
        if len(tensions) >= 3:
            last_3 = tensions[-3:]
            if max(last_3) - min(last_3) < 0.05:
                warnings.append("最近3章张力变化不足，建议增加冲突或转折")

        # Character neglect
        for name, trend in analytics.character_appearance_trends.items():
            if len(trend) >= 3 and all(v == 0 for v in trend[-3:]):
                warnings.append(f"角色 '{name}' 最近3章未出现，考虑是否需要出场")

        # Word count drift
        if analytics.avg_words_per_chapter > 0:
            last_chapter_words = metrics[-1].word_count if metrics else 0
            if last_chapter_words > analytics.avg_words_per_chapter * 2:
                warnings.append(f"最后一章字数({last_chapter_words})是平均值的2倍以上")
            elif analytics.avg_words_per_chapter > 0 and last_chapter_words < analytics.avg_words_per_chapter * 0.3:
                warnings.append(f"最后一章字数({last_chapter_words})不足平均值的30%")

        # Dialogue drought
        if len(analytics.dialogue_trend) >= 3:
            if all(d < 0.1 for d in analytics.dialogue_trend[-3:]):
                warnings.append("最近3章对话密度过低，考虑增加对话场景")

        return warnings

    def _generate_recommendations(self, analytics: StoryAnalytics) -> List[str]:
        recs = []

        tensions = [t for _, t in analytics.tension_curve]
        if tensions:
            avg_tension = sum(tensions) / len(tensions)
            if avg_tension < 0.3:
                recs.append("整体张力偏低，建议增加冲突强度和频率")
            elif avg_tension > 0.8:
                recs.append("整体张力持续高位，建议添加缓冲/舒缓场景避免读者疲劳")

        dialogues = analytics.dialogue_trend
        if dialogues and sum(dialogues) / len(dialogues) < 0.15:
            recs.append("对话比例偏低，增加对话可使叙事更生动")

        # Pacing variety
        pacing = analytics.pacing_trend
        if len(pacing) >= 3:
            if max(pacing) - min(pacing) < 0.1:
                recs.append("节奏变化不足，建议在紧张和舒缓之间交替")

        return recs

    def _compute_suspense_health(self, analytics: StoryAnalytics) -> float:
        """Estimate suspense health based on tension trend."""
        tensions = [t for _, t in analytics.tension_curve]
        if len(tensions) < 2:
            return 1.0

        # Healthy: gradual upward trend with variation
        trend_score = 0.5
        if tensions[-1] > tensions[0]:
            trend_score = 0.8

        # Variation is good
        variation = max(tensions) - min(tensions)
        var_score = min(1.0, variation * 2)

        # Not too flat
        flat_penalty = 0.0
        if len(tensions) >= 3:
            recent = tensions[-3:]
            if max(recent) - min(recent) < 0.03:
                flat_penalty = 0.3

        return max(0.0, min(1.0, (trend_score + var_score) / 2 - flat_penalty))

    def _compute_genre_consistency(self, metrics: List[ChapterMetrics]) -> float:
        """Check if chapter metrics are consistent (no wild swings)."""
        if len(metrics) < 2:
            return 1.0

        dialogue_ratios = [m.dialogue_ratio for m in metrics]
        avg = sum(dialogue_ratios) / len(dialogue_ratios)
        variance = sum((d - avg) ** 2 for d in dialogue_ratios) / len(dialogue_ratios)

        # Low variance is good (consistent style)
        return max(0.0, 1.0 - variance * 10)

    def to_report(self, analytics: StoryAnalytics) -> str:
        """Generate human-readable analytics report."""
        lines = ["=" * 40, "【Story Analytics 报告】", "=" * 40]

        lines.append(f"\n基础数据:")
        lines.append(f"  总章节: {analytics.total_chapters}")
        lines.append(f"  总字数: {analytics.total_words:,}")
        lines.append(f"  平均字数/章: {analytics.avg_words_per_chapter:,.0f}")

        if analytics.tension_curve:
            lines.append(f"\n张力曲线:")
            max_t_len = min(10, len(analytics.tension_curve))
            recent = analytics.tension_curve[-max_t_len:]
            for chap_id, tension in recent:
                bar = "█" * int(tension * 20) + "░" * (20 - int(tension * 20))
                lines.append(f"  Ch{chap_id:02d} [{bar}] {tension:.2f}")

        if analytics.character_appearance_trends:
            lines.append(f"\n角色出场趋势 (最近5章):")
            for name, trend in analytics.character_appearance_trends.items():
                recent_t = trend[-5:] if len(trend) >= 5 else trend
                lines.append(f"  {name}: {recent_t}")

        lines.append(f"\n健康评分:")
        lines.append(f"  悬念健康度: {analytics.suspense_health:.2f}")
        lines.append(f"  风格一致性: {analytics.genre_consistency:.2f}")

        if analytics.warnings:
            lines.append(f"\n警告:")
            for w in analytics.warnings:
                lines.append(f"  - {w}")

        if analytics.recommendations:
            lines.append(f"\n建议:")
            for r in analytics.recommendations:
                lines.append(f"  - {r}")

        lines.append(f"\n{'=' * 40}")
        return "\n".join(lines)

    def to_json(self, analytics: StoryAnalytics) -> Dict[str, Any]:
        """Export analytics as JSON-compatible dict."""
        return {
            "work_id": analytics.work_id,
            "total_chapters": analytics.total_chapters,
            "total_words": analytics.total_words,
            "avg_words_per_chapter": analytics.avg_words_per_chapter,
            "tension_curve": [{"chapter": c, "tension": t} for c, t in analytics.tension_curve],
            "character_appearance_trends": analytics.character_appearance_trends,
            "dialogue_trend": analytics.dialogue_trend,
            "pacing_trend": analytics.pacing_trend,
            "suspense_health": analytics.suspense_health,
            "genre_consistency": analytics.genre_consistency,
            "warnings": analytics.warnings,
            "recommendations": analytics.recommendations,
        }
