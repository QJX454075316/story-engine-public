"""
Mystery/Thriller Genre Plugin — suspense, clues, fair play, red herrings.
"""

from typing import Dict, List, Any, Optional, TYPE_CHECKING
from ...genre_plugin import GenrePlugin, PluginContext

if TYPE_CHECKING:
    from ...writing.style_engine import StyleProfile


class MysteryPlugin(GenrePlugin):
    """Full genre plugin for mystery/suspense/thriller novels."""

    genre_name = "mystery"
    genre_tags = ["悬疑", "推理", "侦探", "刑侦", "犯罪", "mystery", "thriller", "detective"]

    def get_world_rules(self) -> List[str]:
        return [
            "所有线索必须在揭晓前至少提前2章埋下",
            "关键物证/人证必须交代其来源和可靠性",
            "凶手动机必须在揭晓前有至少一处暗示",
            "不在场证明的破解必须有逻辑链条",
            "不得出现角色在不知线索的情况下做出正确推理",
        ]

    def get_character_templates(self) -> List[Dict[str, Any]]:
        return [
            {"archetype": "侦探", "values": ["真相", "正义", "秩序"], "fears": ["冤案", "失控"],
             "desires": ["破案", "理解真相"], "weaknesses": ["过度理性", "忽视情感", "偏执"]},
            {"archetype": "搭档/助手", "values": ["忠诚", "同理心"], "fears": ["辜负信任", "危险"],
             "desires": ["证明自己", "保护他人"], "weaknesses": ["经验不足", "冲动"]},
            {"archetype": "嫌疑人/红鲱鱼", "values": ["自保", "秘密"], "fears": ["被揭穿", "冤屈"],
             "desires": ["洗清嫌疑", "隐藏秘密"], "weaknesses": ["谎话", "过去污点"]},
            {"archetype": "真凶", "values": ["控制", "复仇"], "fears": ["暴露", "被捕"],
             "desires": ["实现计划", "逃脱制裁"], "weaknesses": ["傲慢", "情感创伤"]},
            {"archetype": "关键证人", "values": ["安全", "良知"], "fears": ["报复", "卷入"],
             "desires": ["平安", "说出真相"], "weaknesses": ["恐惧", "记忆模糊"]},
            {"archetype": "幕后黑手", "values": ["权力", "利益"], "fears": ["败露", "背叛"],
             "desires": ["控制局面", "消除威胁"], "weaknesses": ["过度自信", "低估对手"]},
        ]

    def get_plot_patterns(self) -> List[Dict[str, Any]]:
        return [
            {"name": "倒叙破案", "structure": ["发现尸体/案件", "回溯调查", "线索拼图", "红鲱鱼转折", "真相大反转", "指认真凶"],
             "key_beats": ["必须有一个出乎意料但合情合理的真凶", "红鲱鱼转折必须在60%进度前", "最后揭晓必须回收所有伏笔"]},
            {"name": "双线叙事", "structure": ["现在时间线调查", "过去时间线铺垫", "两线交汇揭示关联", "时间线上的秘密"],
             "key_beats": ["两条时间线必须在关键处交汇", "过去线的信息必须在现在线产生作用"]},
            {"name": "密室/不可能犯罪", "structure": ["不可能现场建立", "初步调查无解", "关键细节发现", "破解手法", "揭示动机"],
             "key_beats": ["手法必须物理上合理", "必须在揭晓前给足线索让读者有机会推理"]},
            {"name": "连环案件", "structure": ["第一案: 建立模式", "第二案: 确认模式+红鲱鱼", "第三案: 模式打破/升级", "追查连接点", "终局对决"],
             "key_beats": ["案件之间必须有内在逻辑连接", "至少有一个案件偏离模式作为突破口"]},
            {"name": "心理博弈", "structure": ["棋逢对手", "心理施压", "猫鼠游戏", "意志考验", "终极对决"],
             "key_beats": ["对立双方必须实力均衡", "心理战的每一步必须有明确动机"]},
        ]

    def get_writer_guidelines(self) -> str:
        fair_play_prompt = ""
        try:
            from .clue_manager import ClueManager
            from .fair_play_checker import FairPlayChecker
            report = FairPlayChecker().check_all(ClueManager(), current_chapter=0, total_chapters=0)
            fair_play_prompt = "\n\n" + FairPlayChecker().to_prompt(report)
        except Exception:
            fair_play_prompt = ""
        return """【悬疑/推理小说写作指南】
1. 信息控制: 读者知道的不超过主角知道的，但可以少于主角知道的
2. 线索分布: 每个场景至少包含1条线索或1个疑点，同时可加入1条红鲱鱼
3. 伏笔回收: 每章结尾制造1个悬念，每3章回收1个伏笔
4. 推理呈现: 主角的推理必须有清晰的逻辑链条，不可跳跃
5. 张力维持: 临近揭晓真相时加快节奏，揭晓后留有情感消化空间
6. 红鲱鱼原则: 每个红鲱鱼被排除时必须有合理的逻辑原因
7. 反派深度: 真凶/反派的动机必须足够复杂，不可单薄""" + fair_play_prompt

    def get_critic_dimensions(self) -> Dict[str, Dict[str, Any]]:
        return {
            "clue_fairness": {"weight": 0.15, "description": "线索公平性: 揭晓前线索是否充分可见"},
            "red_herring_quality": {"weight": 0.10, "description": "红鲱鱼质量: 是否合理且不牵强"},
            "logic_chain": {"weight": 0.15, "description": "逻辑链条: 推理是否有跳跃或漏洞"},
            "suspense_maintenance": {"weight": 0.10, "description": "悬念维持: 每章是否有新悬念/进展"},
        }

    def get_style_profile(self) -> Optional["StyleProfile"]:
        from ...writing.style_engine import StyleProfile
        return StyleProfile.zijinchen()
