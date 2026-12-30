"""
Romance Genre Plugin — relationship-driven storytelling.
"""

from typing import Dict, List, Any, Optional, TYPE_CHECKING
from ...genre_plugin import GenrePlugin, PluginContext

if TYPE_CHECKING:
    from ...writing.style_engine import StyleProfile


class RomancePlugin(GenrePlugin):
    genre_name = "romance"
    genre_tags = ["言情", "恋爱", "都市", "romance", "love", "甜宠", "虐恋"]

    def get_world_rules(self) -> List[str]:
        return [
            "情感发展必须有递进逻辑，不可突然从陌生跳变到深爱",
            "误会作为冲突来源时必须有合理的触发事件",
            "外部阻力(家庭/社会/职业)必须有具体的表现形式",
            "关系转折点必须有双方的情感变化作为基础",
            "配角感情线与主线必须有互动或对比关系",
        ]

    def get_character_templates(self) -> List[Dict[str, Any]]:
        return [
            {"archetype": "女主", "values": ["独立", "成长", "爱"], "fears": ["背叛", "失去自我"],
             "desires": ["被理解", "双向奔赴"], "weaknesses": ["犹豫", "心软"]},
            {"archetype": "男主", "values": ["责任", "守护", "尊重"], "fears": ["伤害对方", "不被接纳"],
             "desires": ["获得认可", "给予幸福"], "weaknesses": ["过度保护", "不善表达"]},
            {"archetype": "情敌/考验者", "values": ["追求", "自我证明"], "fears": ["失败", "孤独"],
             "desires": ["赢得爱慕", "证明更好"], "weaknesses": ["执着", "执念"]},
            {"archetype": "闺蜜/红娘", "values": ["友谊", "幸福"], "fears": ["朋友受伤", "失去联系"],
             "desires": ["撮合成功", "见证幸福"], "weaknesses": ["过度干预", "判断主观"]},
            {"archetype": "家长/权威", "values": ["门当户对", "稳定"], "fears": ["子女受伤", "家门蒙羞"],
             "desires": ["子女安稳", "家族延续"], "weaknesses": ["保守", "偏执"]},
            {"archetype": "前任/旧爱", "values": ["怀念", "遗憾"], "fears": ["遗忘", "真正失去"],
             "desires": ["复合", "了结"], "weaknesses": ["放不下", "比较心理"]},
        ]

    def get_plot_patterns(self) -> List[Dict[str, Any]]:
        return [
            {"name": "冤家型", "structure": ["初次冲突/误会", "被迫相处", "逐渐了解", "情感转折", "真情告白", "甜蜜篇"],
             "key_beats": ["从对抗到理解的过程必须有具体的事件链", "转折点必须来自一方看到另一方的另一面"]},
            {"name": "暗恋成真", "structure": ["暗恋铺垫", "机缘靠近", "试探与退缩", "情感爆发点", "双向确认", "关系确立"],
             "key_beats": ["暗恋方的内心戏必须充分", "情感爆发点必须是合理的契机"]},
            {"name": "破镜重圆", "structure": ["重逢契机", "旧伤浮现", "重新认识", "解开心结", "再次选择"],
             "key_beats": ["过去分手的原因必须合理", "复合理由必须比当初分手更有说服力"]},
            {"name": "契约/假戏真做", "structure": ["建立契约", "扮演关系", "假象中的真情", "契约破裂", "真情选择"],
             "key_beats": ["假转真的转折点必须清晰", "契约破裂后的真情流露是高潮"]},
            {"name": "成长型", "structure": ["各自困境", "互相影响", "共同成长", "外部考验", "坚定选择"],
             "key_beats": ["成长必须有具体变化而非简单的时间跳跃", "双方成长方向必须互补"]},
        ]

    def get_writer_guidelines(self) -> str:
        arc_prompt = ""
        try:
            from .relationship_arc_engine import RelationshipArcEngine
            arc_prompt = "\n\n【关系弧约束】\n- 使用好感、信任、依赖、占有欲、误会、张力六个维度推进关系\n- 感情阶段需按吸引期、不确定期、告白期、考验期、深化期、承诺期逐步推进"
        except Exception:
            arc_prompt = ""
        return """【言情/恋爱小说写作指南】
1. 情感递进: 感情发展必须有层次——从注意到在意，从好感到心动，从犹豫到坚定
2. 双向描写: 关键情感转折必须有双方的视角和心理活动
3. 误会管理: 误会持续时间不宜超过3章，解决误会必须有合理契机
4. 张力节奏: 甜虐交替，高潮后给缓冲，虐心后给安抚
5. 对话质量: 男女主对话要有性格特色，通过语言习惯传递人物差异
6. 肢体语言: 适当使用肢体接触作为情感进展的标志物
7. 配角作用: 每个配角必须在主线关系中起到推动或对比作用""" + arc_prompt

    def get_critic_dimensions(self) -> Dict[str, Dict[str, Any]]:
        return {
            "emotional_progression": {"weight": 0.20, "description": "情感递进: 感情发展是否有清晰的层次感"},
            "chemistry_depiction": {"weight": 0.15, "description": "化学反应: 互动是否有张力与火花"},
            "misunderstanding_quality": {"weight": 0.10, "description": "误会设计: 冲突来源是否合理不牵强"},
            "dialogue_characterization": {"weight": 0.10, "description": "对话区分: 角色语言风格是否鲜明"},
        }

    def get_style_profile(self) -> Optional["StyleProfile"]:
        from ...writing.style_engine import StyleProfile
        return StyleProfile.light_novel()
