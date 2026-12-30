"""
Western Fantasy Genre Plugin — magic systems, races, quests, and world-building.
"""

from typing import Dict, List, Any, Optional, TYPE_CHECKING
from ...genre_plugin import GenrePlugin, PluginContext

if TYPE_CHECKING:
    from ...writing.style_engine import StyleProfile


class FantasyPlugin(GenrePlugin):
    genre_name = "fantasy"
    genre_tags = ["西幻", "奇幻", "魔法", "fantasy", "magic", "剑与魔法", "史诗奇幻"]

    def get_world_rules(self) -> List[str]:
        return [
            "魔法体系必须有明确的规则和代价，不可无限使用",
            "种族特性必须保持一致性",
            "力量等级差异必须有可感知的表现形式",
            "世界观的物理/魔法法则一旦建立不可随意打破",
            "重要道具/神器必须有来源、能力和限制三个维度的交代",
            "不同王国/种族之间的政治关系必须有历史原因",
        ]

    def get_character_templates(self) -> List[Dict[str, Any]]:
        return [
            {"archetype": "天选勇者", "values": ["守护", "勇气", "牺牲"], "fears": ["辜负天命", "同伴伤亡"],
             "desires": ["完成使命", "守护世界"], "weaknesses": ["自我怀疑", "负担过重"]},
            {"archetype": "智慧导师", "values": ["知识", "平衡", "传承"], "fears": ["知识失传", "弟子堕落"],
             "desires": ["培养后继", "维护平衡"], "weaknesses": ["年迈体衰", "过于谨慎"]},
            {"archetype": "黑暗君主", "values": ["力量", "秩序", "征服"], "fears": ["被推翻", "弱点暴露"],
             "desires": ["统治世界", "重铸秩序"], "weaknesses": ["傲慢", "偏执"]},
            {"archetype": "精灵游侠", "values": ["自然", "自由", "和谐"], "fears": ["森林毁灭", "族人灭绝"],
             "desires": ["守护自然", "种族存续"], "weaknesses": ["对人类偏见", "远离现代"]},
            {"archetype": "矮人锻造师", "values": ["工艺", "荣誉", "传承"], "fears": ["技艺失传", "山城陷落"],
             "desires": ["铸造神器", "光耀氏族"], "weaknesses": ["固执", "对魔法不信任"]},
            {"archetype": "堕落骑士", "values": ["曾经:荣誉,现在:复仇"], "fears": ["内心的善念", "被救赎"],
             "desires": ["复仇", "证明背叛者的错误"], "weaknesses": ["自我厌恶", "信任缺失"]},
        ]

    def get_plot_patterns(self) -> List[Dict[str, Any]]:
        return [
            {"name": "英雄之旅", "structure": ["平凡世界", "冒险召唤", "拒绝召唤", "遇见导师", "跨越门槛", "考验/盟友/敌人", "接近核心洞穴", "磨难", "获得奖赏", "返回之路", "复活", "携药归来"],
             "key_beats": ["拒绝召唤阶段必须有合理动机", "磨难必须是真正的低谷而非表面困难"]},
            {"name": "寻找圣物", "structure": ["圣物传说建立", "组队出发", "旅途考验", "竞争对手出现", "圣物真相揭示", "最终争夺"],
             "key_beats": ["圣物的能力和代价必须在揭晓时明确", "寻找过程必须有道德层面的考验"]},
            {"name": "王国战争", "structure": ["战争起因", "各方集结", "初战试探", "转折战役", "内部分裂", "终战与和解/毁灭"],
             "key_beats": ["战争必须有双方视角的合理性", "转折战役的结果必须有战术逻辑"]},
            {"name": "命运对决", "structure": ["预言铺垫", "身份觉醒", "力量成长", "命运交锋", "预言真相反转", "最终选择"],
             "key_beats": ["预言必须有多种解读的可能性", "最终选择必须体现角色成长"]},
            {"name": "种族联盟", "structure": ["远古敌人苏醒", "各自为战", "首败启示", "外交斡旋", "联盟形成", "联合决战"],
             "key_beats": ["各族加入联盟必须有各自的动机和代价", "联合决战中各族必须有独特的战斗贡献"]},
        ]

    def get_writer_guidelines(self) -> str:
        extra = ""
        try:
            from .power_system import PowerSystem
            ps = PowerSystem()
            extra = "\n\n" + ps.to_prompt() if ps.to_prompt() else "\n\n【魔法体系约束】\n- 魔法使用必须检查等级、魔力消耗、元素亲和和种族禁忌\n- 高阶魔法需要代价、冷却或材料限制，避免万能魔法"
        except Exception:
            extra = ""
        return """【西方奇幻写作指南】
1. 魔法体系: 每次使用魔法必须有明确的代价(魔力消耗/冷却/材料)，避免万能魔法
2. 种族塑造: 每个种族必须有独特的行为逻辑和文化
3. 世界构建: 地理/历史/政治体系必须首尾一致
4. 力量成长: 主角的成长必须有瓶颈和突破的过程，不可线性升级
5. 史诗感: 通过多个视角和支线展现世界的广阔，但要保持主线的聚焦
6. 命名规范: 人名/地名/魔法名要有统一的语言学逻辑
7. 道德灰度: 反派有理，正派有瑕，避免纯粹的善恶二元""" + extra

    def get_critic_dimensions(self) -> Dict[str, Dict[str, Any]]:
        return {
            "magic_consistency": {"weight": 0.15, "description": "魔法一致性: 魔法使用是否有规则和代价"},
            "world_building_depth": {"weight": 0.12, "description": "世界深度: 世界观是否有层次和细节"},
            "racial_logic": {"weight": 0.08, "description": "种族逻辑: 各族行为是否符合设定"},
            "power_scaling": {"weight": 0.10, "description": "力量尺度: 力量成长是否有合理的节奏"},
        }

    def get_style_profile(self) -> Optional["StyleProfile"]:
        from ...writing.style_engine import StyleProfile
        return StyleProfile.light_novel()
