"""
Historical Genre Plugin — era authenticity, anachronism prevention, period-appropriate customs.
"""

from typing import Dict, List, Any, Optional, TYPE_CHECKING
from ...genre_plugin import GenrePlugin, PluginContext

if TYPE_CHECKING:
    from ...writing.style_engine import StyleProfile


class HistoricalPlugin(GenrePlugin):
    genre_name = "historical"
    genre_tags = ["历史", "historical", "古风", "宫廷", "穿越", "架空历史"]

    def get_world_rules(self) -> List[str]:
        return [
            "器物/制度/用语必须符合设定的历史时代",
            "架空历史需明确交代与真实历史的分叉点",
            "角色行为模式需符合所处时代的道德观念和阶级限制",
            "重大历史事件的时间线必须准确(或明确标注架空改动)",
            "饮食/服饰/建筑/交通等生活细节必须与时代一致",
            "穿越/重生主角的现代知识应用需有合理解释和代价",
        ]

    def get_character_templates(self) -> List[Dict[str, Any]]:
        return [
            {"archetype": "帝王/君主", "values": ["权力", "社稷", "子嗣"], "fears": ["权臣篡位", "王朝衰落"],
             "desires": ["巩固统治", "开创盛世"], "weaknesses": ["孤独", "猜疑"]},
            {"archetype": "谋士/军师", "values": ["智谋", "知遇", "功名"], "fears": ["计策失败", "鸟尽弓藏"],
             "desires": ["辅佐明主", "流芳百世"], "weaknesses": ["自视过高", "情感压抑"]},
            {"archetype": "武将/将军", "values": ["忠诚", "勇武", "气节"], "fears": ["战败", "功高震主"],
             "desires": ["保家卫国", "封侯拜将"], "weaknesses": ["刚直", "不知进退"]},
            {"archetype": "穿越者/重生者", "values": ["生存", "改变命运", "知识"], "fears": ["暴露身份", "蝴蝶效应"],
             "desires": ["利用先知", "改变历史"], "weaknesses": ["时代不适", "过度自信"]},
            {"archetype": "后宫/内宅", "values": ["家族", "地位", "子嗣"], "fears": ["失宠", "构陷"],
             "desires": ["固宠", "家族荣光"], "weaknesses": ["格局受限", "权力依赖"]},
            {"archetype": "商贾/工匠", "values": ["财富", "技艺", "传承"], "fears": ["抄没", "技术失传"],
             "desires": ["富甲一方", "突破阶层"], "weaknesses": ["地位低下", "官府压榨"]},
        ]

    def get_plot_patterns(self) -> List[Dict[str, Any]]:
        return [
            {"name": "王朝兴衰", "structure": ["新朝建立", "盛世隐忧", "矛盾积累", "危机爆发", "中兴或覆灭", "历史评价"],
             "key_beats": ["兴衰必须有制度性的原因而非个人善恶", "转折点必须符合历史逻辑"]},
            {"name": "权谋争斗", "structure": ["势力划分", "暗流涌动", "试探交锋", "关键事件扳机", "多方博弈", "胜败分野"],
             "key_beats": ["各方势力必须有清晰的利益诉求", "计谋的实施和破解必须有逻辑链条"]},
            {"name": "穿越逆袭", "structure": ["穿越/重生", "时代适应", "知识变现", "蝴蝶效应", "身份危机", "影响历史"],
             "key_beats": ["现代知识的应用必须有合理的时代适应过程", "蝴蝶效应必须是不可控的"]},
            {"name": "家族兴衰", "structure": ["家族荣景", "内忧外患", "关键抉择", "衰落或中兴", "传承与变迁"],
             "key_beats": ["家族命运必须与时代变迁交织", "个人选择在时代洪流中的局限性"]},
            {"name": "科举仕途", "structure": ["寒窗苦读", "乡试会试", "入仕初体验", "官场历练", "权位抉择", "致仕或陨落"],
             "key_beats": ["官场规则必须符合所选历史时期", "主角的晋升和压力必须有真实感"]},
        ]

    def get_writer_guidelines(self) -> str:
        era_prompt = ""
        try:
            from .historical_validator import HistoricalValidator
            era_prompt = "\n\n" + HistoricalValidator().to_prompt()
        except Exception:
            era_prompt = ""
        return """【历史小说写作指南】
1. 时代准确: 器物/制度/称谓必须核查时代
2. 生活细节: 饮食/服饰/建筑/交通/货币等日常细节是沉浸感的基础
3. 思想局限: 角色的价值观必须放在时代背景中理解，不可强行现代化
4. 架空标注: 架空历史必须在前言或开篇明确交代改编之处
5. 典故意蕴: 正确使用典故可以增加深度，误用则破坏信任
6. 阶级真实: 不同阶层角色的语言/行为/思维模式必须有差异
7. 节奏把控: 历史小说易陷入说明文--用角色行动和对话传递历史信息""" + era_prompt

    def get_critic_dimensions(self) -> Dict[str, Dict[str, Any]]:
        return {
            "historical_accuracy": {"weight": 0.18, "description": "时代准确性: 器物/制度/用语是否准确"},
            "era_atmosphere": {"weight": 0.12, "description": "时代氛围: 生活细节是否具有沉浸感"},
            "character_era_fit": {"weight": 0.08, "description": "角色时代感: 思想行为是否符合时代背景"},
            "anachronism_avoidance": {"weight": 0.12, "description": "穿帮检测: 是否有明显的历史错误"},
        }

    def get_style_profile(self) -> Optional["StyleProfile"]:
        from ...writing.style_engine import StyleProfile
        return StyleProfile.western_bestseller()
