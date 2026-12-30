"""
Drama Planner (P3) — assigns drama types and provides scene-level dramatic guidance.

Drama types: reveal / reversal / escalation / delay / misdirection
Provides writing tips for each type to inject into LLM scene planning prompts.
"""

from typing import Dict, List, Optional

DRAMA_TYPES: Dict[str, str] = {
    "reveal":       "揭示真相",
    "reversal":     "反转",
    "escalation":   "冲突升级",
    "delay":        "延宕蓄势",
    "misdirection": "误导转向",
}

DRAMA_WRITING_TIPS: Dict[str, str] = {
    "reveal": (
        "揭示型场景写作要点："
        "1）信息要分层透露，不要一次性倒出；"
        "2）揭示前要有铺垫（伏笔在前文埋下）；"
        "3）揭示瞬间要有情感冲击力，让读者感到'原来如此'；"
        "4）揭示后应立即展示角色反应，通过角色的情绪变化来放大揭示的重量。"
    ),
    "reversal": (
        "反转型场景写作要点："
        "1）反转要出人意料但合乎逻辑，读者回看能找到线索；"
        "2）反转前营造确定性预期，让读者相信某种结论；"
        "3）反转瞬间用简洁有力的表述，避免拖泥带水；"
        "4）反转后让角色重新评估之前的所有信息，产生新的行动方向。"
    ),
    "escalation": (
        "升级型场景写作要点："
        "1）冲突要有递进感：从口头争执→行动对抗→不可挽回的决裂；"
        "2）每次升级都要付出代价（关系恶化/资源损失/心理创伤）；"
        "3）升级过程中角色立场要鲜明，各自的核心利益被触碰；"
        "4）场景结尾要有'回不去了'的感觉，读者感到下一章必须解决这个问题。"
    ),
    "delay": (
        "延宕型场景写作要点："
        "1）延宕不是拖延——是在积蓄张力和埋设伏笔；"
        "2）通过环境描写、内心独白、次要情节线来'慢下来'；"
        "3）延宕中要有暗示（读者隐约感到风暴将至）；"
        "4）延宕后紧接着爆发场景，形成张弛节奏。"
    ),
    "misdirection": (
        "误导型场景写作要点："
        "1）误导要给出足够的'假线索'让读者形成错误判断；"
        "2）同时埋下真相的暗示（读者忽略、事后恍然的细节）；"
        "3）误导不能靠角色降智——角色基于合理信息做出错误推断；"
        "4）误导揭穿时要有'aha moment'，角色的思维路径被重新定向。"
    ),
}

DRAMA_ARC_POSITIONS: Dict[str, str] = {
    "reveal":       "mid",        # Best in middle chapters (mystery payoffs, character backstory)
    "reversal":     "late",       # Best in late chapters (climax twists)
    "escalation":   "mid_late",   # Best in middle-to-late chapters (rising action)
    "delay":        "early_mid",  # Best in early chapters (setup, world-building)
    "misdirection": "any",        # Works anywhere
}


class DramaPlanner:
    """Provides drama-type suggestions and scene-level dramatic writing guidance."""

    def suggest_drama_type(
        self,
        chapter_order: int,
        total_chapters: int = 30,
        scene_position: int = 0,
        scene_count: int = 3,
    ) -> str:
        """
        Suggest the best drama type based on chapter position within the story.

        Logic:
        - Early chapters (0-20%): delay (setup) or reveal (world/character intro)
        - Early-mid (20-40%): escalation begins, misdirection
        - Mid (40-60%): reveal (midpoint twist), escalation peaks
        - Mid-late (60-80%): reversal, escalation converging
        - Late (80-100%): reversal (climax), reveal (resolution)
        """
        if total_chapters <= 0:
            total_chapters = 30
        ratio = chapter_order / total_chapters

        first_scene = scene_position == 0
        last_scene = scene_position >= scene_count - 1

        if ratio < 0.2:
            if first_scene:
                return "delay"
            return "reveal"
        elif ratio < 0.4:
            if last_scene:
                return "escalation"
            return "misdirection"
        elif ratio < 0.6:
            if scene_position == scene_count // 2:
                return "reveal"
            return "escalation"
        elif ratio < 0.8:
            if last_scene:
                return "reversal"
            return "escalation"
        else:
            if first_scene:
                return "escalation"
            return "reversal"

    def get_writing_guidance(self, drama_type: str) -> str:
        """Get writing tips for a specific drama type."""
        return DRAMA_WRITING_TIPS.get(drama_type, "")

    def get_scene_guidance(
        self,
        drama_type: str,
        scene_objective: str = "",
        scene_conflict: str = "",
    ) -> str:
        """
        Get scene-level guidance combining drama type with specific scene objectives.

        Returns a compact string suitable for injection into LLM writing prompts.
        """
        tip = DRAMA_WRITING_TIPS.get(drama_type, "")
        label = DRAMA_TYPES.get(drama_type, drama_type)

        parts = [f"【戏剧类型：{label}】"]
        if tip:
            parts.append(tip)
        if scene_objective:
            parts.append(f"本场景目标：{scene_objective}")
        if scene_conflict:
            parts.append(f"核心冲突：{scene_conflict}")

        return "\n".join(parts)

    def plan_drama_sequence(
        self,
        chapter_order: int,
        num_scenes: int,
        total_chapters: int = 30,
    ) -> List[str]:
        """
        Plan a drama type sequence for all scenes in a chapter.

        Returns a list of drama_type strings, one per scene.
        Ensures the sequence has proper dramatic rhythm.
        """
        if num_scenes <= 0:
            return []

        sequence: List[str] = []
        for i in range(num_scenes):
            dt = self.suggest_drama_type(
                chapter_order=chapter_order,
                total_chapters=total_chapters,
                scene_position=i,
                scene_count=num_scenes,
            )
            # Avoid adjacent identical drama types
            if sequence and dt == sequence[-1] and dt != "escalation":
                alternates = [t for t in DRAMA_TYPES if t != dt]
                # Pick based on position
                ratio = chapter_order / max(total_chapters, 1)
                if ratio < 0.4:
                    dt = "misdirection" if dt != "misdirection" else "reveal"
                else:
                    dt = "escalation" if dt != "escalation" else "reversal"
            sequence.append(dt)

        return sequence

    def get_drama_prompt_hint(self, chapter_order: int, num_scenes: int,
                              total_chapters: int = 30) -> str:
        """
        Generate a compact prompt hint for LLM scene planning,
        suggesting drama types for each scene position.
        """
        if num_scenes <= 0:
            return ""

        sequence = self.plan_drama_sequence(chapter_order, num_scenes, total_chapters)
        hints = []
        for i, dt in enumerate(sequence):
            label = DRAMA_TYPES.get(dt, dt)
            hints.append(f"场景{i+1}: 推荐戏剧类型={label}")
        return " | ".join(hints)
