"""
Xianxia/Cultivation Genre Plugin — cultivation realms, power scaling, sects.
"""

from typing import Dict, List, Any, Optional, TYPE_CHECKING
from ...genre_plugin import GenrePlugin, PluginContext

if TYPE_CHECKING:
    from ...writing.style_engine import StyleProfile


class XianxiaPlugin(GenrePlugin):
    """Full genre plugin for xianxia/xuanhuan/cultivation novels."""

    genre_name = "xianxia"
    genre_tags = ["仙侠", "玄幻", "修真", "修仙", "武道", "武侠", "江湖", "xianxia", "xuanhuan", "cultivation", "wuxia"]

    def get_world_rules(self) -> List[str]:
        return [
            "修炼体系必须自洽: 境界提升需要明确的条件(资源/感悟/机缘)",
            "力量体系不可崩坏: 高境界对低境界是碾压优势，不可轻易越级挑战",
            "世界观需层级递进: 飞升/换地图需有铺垫，新世界与旧世界有逻辑关联",
            "资源系统需稳定: 灵石/丹药/功法的稀缺性和价值需保持一致",
            "因果/天道规则: 设定后不可前后矛盾",
            "势力体系: 宗门的等级、传承、资源分配需逻辑自洽",
        ]

    def get_character_templates(self) -> List[Dict[str, Any]]:
        return [
            {"archetype": "天命主角", "values": ["变强", "守护", "自由"], "fears": ["无力保护", "被抛弃"],
             "desires": ["最强", "掌控命运"], "weaknesses": ["重情义", "执念", "过度自信"]},
            {"archetype": "红颜/知己", "values": ["陪伴", "成长"], "fears": ["拖累", "被遗忘"],
             "desires": ["并肩同行", "被认可"], "weaknesses": ["情感依赖", "实力差距"]},
            {"archetype": "老爷爷/导师", "values": ["传承", "使命"], "fears": ["道统断绝", "看走眼"],
             "desires": ["培养传人", "完成遗愿"], "weaknesses": ["残魂/限制", "过度保护"]},
            {"archetype": "宿敌/竞争者", "values": ["超越", "证明"], "fears": ["被超越", "平庸"],
             "desires": ["最强", "打败主角"], "weaknesses": ["傲慢", "心魔", "嫉妒"]},
            {"archetype": "宗门长老", "values": ["宗门利益", "规矩"], "fears": ["宗门衰落", "外敌"],
             "desires": ["壮大宗门", "维持秩序"], "weaknesses": ["保守", "门户之见"]},
            {"archetype": "散修/独行者", "values": ["自由", "生存"], "fears": ["被束缚", "欠人情"],
             "desires": ["逍遥自在", "秘密突破"], "weaknesses": ["资源匮乏", "孤僻"]},
        ]

    def get_plot_patterns(self) -> List[Dict[str, Any]]:
        return [
            {"name": "废材逆袭", "structure": ["天赋测试失败/被废", "获得机缘(戒指/传承/重生)", "低调修炼", "初露锋芒", "打脸碾压", "新地图开启"],
             "key_beats": ["金手指必须在前期展示", "第一次打脸必须在30%进度前", "每次升级后有冷却/巩固期"]},
            {"name": "宗门争霸", "structure": ["宗门困境", "势力博弈", "资源争夺", "阴谋浮现", "宗门大战", "战后重建"],
             "key_beats": ["势力对比需量化", "每次冲突有资源/地盘得失", "大战后必须有势力格局变化"]},
            {"name": "秘境探险", "structure": ["秘境现世", "各方汇聚", "外围探索", "核心区域", "至宝争夺", "秘境崩塌/逃生"],
             "key_beats": ["秘境规则需预先设定", "机缘与风险必须匹配", "至少1个角色在秘境中突破"]},
            {"name": "因果复仇", "structure": ["血仇/冤案建立", "隐忍蓄力", "暗中调查", "逐个清算", "终局对质"],
             "key_beats": ["复仇动机需充分铺垫", "每个被清算对象的罪行需具体", "复仇过程中主角必须有道德拷问"]},
            {"name": "飞升之路", "structure": ["达到当前世界巅峰", "发现世界真相/上限", "寻找飞升之法", "飞升劫/考验", "进入新世界"],
             "key_beats": ["必须铺垫当前世界的局限性", "飞升必须有代价/牺牲", "新世界与旧世界的等级差需明确"]},
        ]

    def get_writer_guidelines(self) -> str:
        subsystem_prompt = ""
        try:
            from .cultivation_engine import CultivationEngine
            from .power_balance_checker import PowerBalanceChecker, PowerBalanceReport
            from .sect_engine import SectEngine
            balance = PowerBalanceChecker(CultivationEngine()).to_prompt(PowerBalanceReport())
            sect = SectEngine().to_prompt()
            parts = [balance]
            if sect:
                parts.append(sect)
            subsystem_prompt = "\n\n" + "\n\n".join(parts)
        except Exception:
            subsystem_prompt = ""
        return """【仙侠/玄幻小说写作指南】
1. 境界清晰: 每次境界提升需有明确的突破描写(资源+感悟+机缘)
2. 力量平衡: 越级挑战需有充分理由(秘法/法宝/阵法/克制关系)，不可随意越级
3. 资源稀缺性: 灵药/功法/法宝的获取难度与价值成正比
4. 奇遇节奏: 每次奇遇后必须有消化期，不可连续获得机缘
5. 战斗描写: 招式有名称和效果，战斗有策略和变数，不单调堆叠
6. 世界观递进: 新地图/新体系出现前至少3章铺垫
7. 因果逻辑: 主角的每一次变强都有合理的代价或付出""" + subsystem_prompt

    def get_critic_dimensions(self) -> Dict[str, Dict[str, Any]]:
        return {
            "power_balance": {"weight": 0.15, "description": "力量平衡: 境界差距是否一致，越级是否有合理解释"},
            "cultivation_logic": {"weight": 0.10, "description": "修炼逻辑: 突破描写是否充分，资源获取是否合理"},
            "world_consistency": {"weight": 0.10, "description": "世界观一致性: 新设定是否与旧设定矛盾"},
            "battle_quality": {"weight": 0.10, "description": "战斗质量: 战斗是否有策略和变化"},
        }

    def get_style_profile(self) -> Optional["StyleProfile"]:
        from ...writing.style_engine import StyleProfile
        return StyleProfile.chendong()
