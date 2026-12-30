"""
Style Engine — P5 of Story Engine v6.
Controls prose style independent of genre.
Supports: web_novel_fast / literary / light_novel / western_bestseller
and custom author presets.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class StyleProfile:
    """Quantified prose style parameters."""

    pace: float = 0.5                # 0-1: slow → fast
    dialogue_ratio: float = 0.35     # 0-1: narration → dialogue heavy
    description_ratio: float = 0.25  # 0-1: minimal → dense description
    psychology_ratio: float = 0.15   # 0-1: action-focused → internal-monologue
    sentence_length: str = "medium"  # short / medium / long
    emotion_density: float = 0.3     # 0-1: cool → emotionally charged
    twist_frequency: float = 0.3     # 0-1: linear → twist-heavy
    battle_density: float = 0.0      # 0-1: no combat → combat-heavy
    world_building: str = "medium"   # light / medium / heavy
    power_growth: float = 0.0        # 0-1: static → fast power growth
    humor_ratio: float = 0.05        # 0-1: serious → comedic
    name: str = ""

    @classmethod
    def web_novel_fast(cls) -> "StyleProfile":
        return cls(pace=0.85, dialogue_ratio=0.30, description_ratio=0.15,
                   psychology_ratio=0.05, sentence_length="short", emotion_density=0.4,
                   twist_frequency=0.5, battle_density=0.6, world_building="medium",
                   power_growth=0.7, humor_ratio=0.1, name="快节奏网文")

    @classmethod
    def literary(cls) -> "StyleProfile":
        return cls(pace=0.25, dialogue_ratio=0.25, description_ratio=0.40,
                   psychology_ratio=0.30, sentence_length="long", emotion_density=0.7,
                   twist_frequency=0.2, battle_density=0.1, world_building="heavy",
                   power_growth=0.1, humor_ratio=0.05, name="出版文学")

    @classmethod
    def light_novel(cls) -> "StyleProfile":
        return cls(pace=0.6, dialogue_ratio=0.45, description_ratio=0.20,
                   psychology_ratio=0.20, sentence_length="medium", emotion_density=0.6,
                   twist_frequency=0.4, battle_density=0.3, world_building="light",
                   power_growth=0.5, humor_ratio=0.2, name="日轻小说")

    @classmethod
    def western_bestseller(cls) -> "StyleProfile":
        return cls(pace=0.75, dialogue_ratio=0.30, description_ratio=0.20,
                   psychology_ratio=0.10, sentence_length="short", emotion_density=0.35,
                   twist_frequency=0.6, battle_density=0.1, world_building="light",
                   power_growth=0.0, humor_ratio=0.1, name="美式畅销书")

    @classmethod
    def zijinchen(cls) -> "StyleProfile":
        return cls(pace=0.8, dialogue_ratio=0.45, description_ratio=0.15,
                   psychology_ratio=0.10, sentence_length="short", emotion_density=0.3,
                   twist_frequency=0.7, battle_density=0.0, world_building="light",
                   power_growth=0.0, humor_ratio=0.02, name="紫金陈-社会派悬疑")

    @classmethod
    def higashino(cls) -> "StyleProfile":
        return cls(pace=0.45, dialogue_ratio=0.30, description_ratio=0.20,
                   psychology_ratio=0.35, sentence_length="medium", emotion_density=0.7,
                   twist_frequency=0.5, battle_density=0.0, world_building="light",
                   power_growth=0.0, humor_ratio=0.05, name="东野圭吾-心理悬疑")

    @classmethod
    def maoni(cls) -> "StyleProfile":
        return cls(pace=0.3, dialogue_ratio=0.25, description_ratio=0.40,
                   psychology_ratio=0.25, sentence_length="long", emotion_density=0.65,
                   twist_frequency=0.3, battle_density=0.25, world_building="heavy",
                   power_growth=0.2, humor_ratio=0.1, name="猫腻-文青玄幻")

    @classmethod
    def chendong(cls) -> "StyleProfile":
        return cls(pace=0.85, dialogue_ratio=0.25, description_ratio=0.15,
                   psychology_ratio=0.05, sentence_length="short", emotion_density=0.45,
                   twist_frequency=0.6, battle_density=0.7, world_building="heavy",
                   power_growth=0.8, humor_ratio=0.1, name="辰东-爽文玄幻")


class StyleEngine:
    """Converts StyleProfile into Writer-executable prose instructions."""

    def to_prompt(self, profile: StyleProfile) -> str:
        lines = [f"【文风执行 — {profile.name or '自定义'}】"]

        if profile.pace >= 0.8:
            lines.append("- 节奏: 极快。短句为主，场景切换迅速，减少过渡描写。")
        elif profile.pace >= 0.6:
            lines.append("- 节奏: 较快。控制场景长度，保持情节推进速度。")
        elif profile.pace >= 0.4:
            lines.append("- 节奏: 适中。张弛有度，在关键处放慢，推进处加快。")
        elif profile.pace >= 0.2:
            lines.append("- 节奏: 偏慢。允许场景充分展开，注重氛围铺垫。")
        else:
            lines.append("- 节奏: 极慢。重描写轻推进，每个场景从容展开。")

        if profile.dialogue_ratio >= 0.4:
            lines.append(f"- 对话密度: 高。大量使用对话推进剧情，减少叙述性总结。")
        elif profile.dialogue_ratio >= 0.25:
            lines.append(f"- 对话密度: 适中。对话与叙述交替推进。")
        else:
            lines.append(f"- 对话密度: 低。以叙述和描写为主，对话精炼克制。")

        if profile.description_ratio >= 0.35:
            lines.append(f"- 描写密度: 高。丰富感官细节，环境/服饰/表情充分描写。")
        elif profile.description_ratio >= 0.2:
            lines.append(f"- 描写密度: 适中。关键场景详细描写，过渡场景简略。")
        else:
            lines.append(f"- 描写密度: 低。以行动和对话驱动，描写简洁。")

        if profile.psychology_ratio >= 0.3:
            lines.append(f"- 心理描写: 深入。充分展现角色内心活动、独白和情感冲突。")
        elif profile.psychology_ratio >= 0.15:
            lines.append(f"- 心理描写: 适度。关键时刻穿插内心活动。")
        else:
            lines.append(f"- 心理描写: 克制。通过行动和对话间接表达内心。")

        sl_map = {
            "short": "- 句子长度: 短句为主 (15-25字)。",
            "medium": "- 句子长度: 中句为主 (25-40字)，短句用于紧张处，长句用于抒情处。",
            "long": "- 句子长度: 长句为主 (40+字)，用复合句表达复杂情感和场景。",
        }
        lines.append(sl_map.get(profile.sentence_length, sl_map["medium"]))

        if profile.emotion_density >= 0.6:
            lines.append(f"- 情感浓度: 高。每个场景注入强烈情感色彩。")
        elif profile.emotion_density >= 0.3:
            lines.append(f"- 情感浓度: 适中。关键时刻充分释放情感。")
        else:
            lines.append(f"- 情感浓度: 克制。冷静叙述，情感通过行动间接流露。")

        if profile.twist_frequency >= 0.5:
            lines.append("- 转折频率: 高。每章至少1-2个意外转折。")
        if profile.battle_density >= 0.3:
            lines.append("- 战斗密度: 高。详细战斗描写，招式/策略清晰呈现。")
        wb_map = {"heavy": "- 世界观呈现: 重度。", "medium": "- 世界观呈现: 适度。", "light": "- 世界观呈现: 轻量。"}
        if profile.world_building in wb_map:
            lines.append(wb_map[profile.world_building])

        return "\n".join(lines)

    def analyze(self, text: str) -> StyleProfile:
        """Analyze existing text to estimate style parameters (rule-based)."""
        if not text:
            return StyleProfile()

        sentences = [s.strip() for s in text.replace("！","。").replace("？","。").replace("\n","。").split("。") if s.strip()]
        total_chars = len(text)
        total_sents = max(len(sentences), 1)
        avg_sent_len = total_chars / total_sents

        if avg_sent_len < 25:
            sl = "short"
        elif avg_sent_len < 45:
            sl = "medium"
        else:
            sl = "long"

        quote_chars = text.count("「")+text.count("」")+text.count('"')+text.count("'")+text.count(""")+text.count(""")
        dialogue_ratio = min(1.0, quote_chars / max(total_chars, 1) * 4)

        desc_markers = ["的","地","着","了","在","从"]
        desc_count = sum(text.count(m) for m in desc_markers)
        description_ratio = min(1.0, desc_count / max(total_chars, 1) * 3)

        psych_markers = ["想","觉得","感到","心中","内心","暗自","心道"]
        psych_count = sum(text.count(m) for m in psych_markers)
        psychology_ratio = min(1.0, psych_count / total_sents * 0.5)

        emotion_words = ["怒","喜","哀","惧","惊","忧","恨","爱","悲","痛","笑","哭","泪"]
        emotion_count = sum(text.count(e) for e in emotion_words)
        emotion_density = min(1.0, emotion_count / total_sents * 2)

        return StyleProfile(
            pace=min(1.0, 1.0 / max(avg_sent_len / 20, 1.0)),
            dialogue_ratio=dialogue_ratio, description_ratio=description_ratio,
            psychology_ratio=psychology_ratio, sentence_length=sl,
            emotion_density=emotion_density,
        )

    def mix(self, a: StyleProfile, b: StyleProfile, ratio: float = 0.5) -> StyleProfile:
        """Blend two style profiles. ratio=0.0 → all A, ratio=1.0 → all B."""
        r = max(0.0, min(1.0, ratio))
        return StyleProfile(
            pace=a.pace*(1-r)+b.pace*r,
            dialogue_ratio=a.dialogue_ratio*(1-r)+b.dialogue_ratio*r,
            description_ratio=a.description_ratio*(1-r)+b.description_ratio*r,
            psychology_ratio=a.psychology_ratio*(1-r)+b.psychology_ratio*r,
            sentence_length=b.sentence_length if r>0.5 else a.sentence_length,
            emotion_density=a.emotion_density*(1-r)+b.emotion_density*r,
            twist_frequency=a.twist_frequency*(1-r)+b.twist_frequency*r,
            battle_density=a.battle_density*(1-r)+b.battle_density*r,
            world_building=b.world_building if r>0.5 else a.world_building,
            power_growth=a.power_growth*(1-r)+b.power_growth*r,
            humor_ratio=a.humor_ratio*(1-r)+b.humor_ratio*r,
            name=f"{a.name}+{b.name}",
        )
