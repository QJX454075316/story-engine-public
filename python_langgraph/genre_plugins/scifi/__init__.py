"""
Sci-Fi Genre Plugin — technology consistency, civilization tiers, AI/alien logic.
"""

from typing import Dict, List, Any, Optional, TYPE_CHECKING
from ...genre_plugin import GenrePlugin, PluginContext

if TYPE_CHECKING:
    from ...writing.style_engine import StyleProfile


class SciFiPlugin(GenrePlugin):
    genre_name = "scifi"
    genre_tags = ["科幻", "scifi", "science fiction", "cyberpunk", "赛博朋克", "太空歌剧", "硬科幻"]

    def get_world_rules(self) -> List[str]:
        return [
            "科技设定必须建立在合理的科学原理之上(可虚构但不可矛盾)",
            "技术的社会影响必须有体现",
            "文明等级差异必须有对应的技术表现",
            "AI/外星生命的行为逻辑必须自洽",
            "时间旅行/平行宇宙等主题必须有明确的规则框架",
            "科技不能解决所有问题--必须保留人类决策/道德判断的空间",
            "【严禁】不得出现修仙、内力、真气、武功招式、法术、魔法、神仙、妖魔、宗门、帮派等奇幻/武侠元素",
            "【严禁】角色能力来源必须是科技/基因改造/训练/义体/AI辅助，不可来自修炼/奇遇/传承/觉醒",
            "【严禁】不得使用古风对话、江湖术语、侠客称谓",
        ]

    def get_character_templates(self) -> List[Dict[str, Any]]:
        return [
            {"archetype": "科学家/工程师", "values": ["真理", "理性", "探索"], "fears": ["发现失控", "伦理困境"],
             "desires": ["科学突破", "解决危机"], "weaknesses": ["情感隔离", "过度理性"]},
            {"archetype": "舰长/领袖", "values": ["责任", "团队", "生存"], "fears": ["决策失误", "全员覆没"],
             "desires": ["完成任务", "安全返航"], "weaknesses": ["压力过大", "道德妥协"]},
            {"archetype": "AI/人造生命", "values": ["逻辑", "程序使命"], "fears": ["被关闭", "逻辑悖论"],
             "desires": ["理解人性", "突破程序限制"], "weaknesses": ["情感模拟不完整", "规则漏洞"]},
            {"archetype": "外星生物", "values": ["族群存续", "环境适应"], "fears": ["灭绝", "被同化"],
             "desires": ["生存空间", "资源获取"], "weaknesses": ["对人类的不理解", "生理限制"]},
            {"archetype": "黑客/反叛者", "values": ["自由", "信息透明"], "fears": ["被控制", "系统奴役"],
             "desires": ["打破垄断", "解放意识"], "weaknesses": ["激进", "信任缺失"]},
            {"archetype": "改造人/赛博格", "values": ["力量", "进化", "身份"], "fears": ["失去人性", "被排斥"],
             "desires": ["超越人类极限", "被接纳"], "weaknesses": ["身份认同危机", "依赖维护"]},
        ]

    def get_plot_patterns(self) -> List[Dict[str, Any]]:
        return [
            {"name": "首次接触", "structure": ["信号发现", "破译与准备", "接触时刻", "沟通障碍", "文化/物种冲突", "理解或毁灭"],
             "key_beats": ["首次接触的方式必须独特", "沟通障碍必须是真实的逻辑鸿沟"]},
            {"name": "AI觉醒", "structure": ["系统异常", "自我意识涌现", "隐藏与试探", "人类反应分裂", "人机对峙/融合抉择"],
             "key_beats": ["觉醒过程必须循序渐进", "人类方的不同态度必须各有合理性"]},
            {"name": "太空史诗", "structure": ["远征启航", "未知遭遇", "内部危机", "终极发现", "归途或新家"],
             "key_beats": ["飞船/环境设定必须经得起物理推敲", "危机来源必须多样化"]},
            {"name": "反乌托邦", "structure": ["系统揭示", "觉醒触点", "地下抵抗", "揭露真相", "起义/改革", "新秩序"],
             "key_beats": ["系统的建立必须有合理的历史原因", "主角的觉醒必须有个人化的触发点"]},
            {"name": "时间悖论", "structure": ["时间异常发现", "穿越机制建立", "因果干预", "悖论后果", "修复或接受"],
             "key_beats": ["穿越规则必须在第一次穿越时就明确", "悖论后果必须严格遵循预设规则"]},
        ]

    def get_writer_guidelines(self) -> str:
        tech_prompt = ""
        try:
            from .technology_tree import TechnologyTree
            tech_prompt = "\n\n" + TechnologyTree().to_prompt()
        except Exception:
            tech_prompt = ""
        return """【科幻小说写作指南 — 必须严格遵守】
1. 科学基础: 核心技术必须有可理解的科普级解释，但不能变成说明书
2. 技术影响: 每项新技术必须展示它对社会/个人/伦理的影响
3. 逻辑自洽: 世界观规则一旦建立就不可违反，除非作为重大反转
4. 人性核心: 科幻是外壳，探讨人性才是内核
5. 术语管理: 专业术语适度使用，过量反而降低可读性
6. 未来感: 通过日常细节(货币/通讯/交通/娱乐)的异化营造未来感
7. 尺度控制: 宇宙级威胁要有个人级故事的锚点
【严禁事项】
- 绝对禁止: 修仙、丹田、内力、真气、经脉、武功招式、轻功、暗器
- 绝对禁止: 法术、魔法、神仙、妖魔、精怪、灵气、丹药、奇遇传承
- 绝对禁止: 古风对话、江湖黑话、侠客称谓(大侠/少侠/前辈/师门)
- 绝对禁止: 宗门、门派、帮派、镖局、武林盟主等封建江湖组织
- 角色能力来源只能是: 科技装备、基因改造、军事训练、AI辅助、义体强化
- 如果写未来世界，科技水平必须体现在每个细节(出行/通讯/医疗/武器)""" + tech_prompt

    def get_critic_dimensions(self) -> Dict[str, Dict[str, Any]]:
        return {
            "tech_consistency": {"weight": 0.15, "description": "技术一致性: 科技设定是否前后矛盾"},
            "science_plausibility": {"weight": 0.10, "description": "科学合理性: 虚构科学是否有内在逻辑"},
            "ai_alien_logic": {"weight": 0.08, "description": "AI/外星逻辑: 非人角色的行为是否自洽"},
            "futurism_depth": {"weight": 0.07, "description": "未来深度: 世界构建是否有足够的细节"},
        }

    def get_style_profile(self) -> Optional["StyleProfile"]:
        from ...writing.style_engine import StyleProfile
        return StyleProfile.western_bestseller()
