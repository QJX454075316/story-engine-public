"""
Historical Validator — prevents anachronisms in historical fiction.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class EraRules:
    era: str
    dynasties: List[str] = field(default_factory=list)
    social_system: str = ""
    currency: str = ""
    forbidden_objects: List[str] = field(default_factory=list)
    forbidden_phrases: List[str] = field(default_factory=list)
    customs: List[str] = field(default_factory=list)
    technology_level: str = ""


ERA_RULES = {
    "先秦": EraRules(
        era="先秦", dynasties=["夏", "商", "周", "春秋", "战国"],
        social_system="封建制/世卿世禄", currency="布币/刀币/圜钱",
        forbidden_objects=["纸", "火药", "印刷品", "瓷器(成熟)", "银票", "茶(普及)"],
        forbidden_phrases=["朕(皇帝自称)", "陛下(战国后)", "科举", "太监", "巡抚"],
        customs=["祭祀", "占卜", "六艺"],
        technology_level="青铜器到铁器过渡",
    ),
    "秦汉": EraRules(
        era="秦汉", dynasties=["秦", "西汉", "新莽", "东汉"],
        social_system="郡县制(秦)/郡国并行(汉)", currency="半两钱/五铢钱",
        forbidden_objects=["火药", "印刷品", "瓷器(成熟白瓷)", "椅子(普遍)"],
        forbidden_phrases=["科举(隋后)", "太监(唐后)", "缠足(宋后)", "八股文"],
        customs=["冠礼", "婚礼六礼", "丧服制度"],
        technology_level="铁器成熟期",
    ),
    "唐宋": EraRules(
        era="唐宋", dynasties=["唐", "五代", "宋(北/南)"],
        social_system="三省六部/科举制", currency="开元通宝/交子(宋)",
        forbidden_objects=["火枪", "眼镜", "钟表", "卷烟", "马铃薯", "辣椒"],
        forbidden_phrases=["八股文(明后)", "旗袍(清)", "丞相(明废除)", "锦衣卫(明)"],
        customs=["科举", "诗词", "茶道", "元宵灯会"],
        technology_level="火药初用/印刷术成熟",
    ),
    "明清": EraRules(
        era="明清", dynasties=["明", "清"],
        social_system="内阁制(明)/军机处(清)/八股科举", currency="银两/铜钱/银元(晚清)",
        forbidden_objects=["电话", "电报(晚清前)", "汽车", "飞机", "塑料"],
        forbidden_phrases=["同志", "科学(作为现代概念)", "民主", "手机"],
        customs=["八股科举", "缠足(清前中期)", "旗袍(晚清)"],
        technology_level="火药武器/早期工业(晚清)",
    ),
}


class HistoricalValidator:
    """Checks historical consistency to prevent anachronisms."""

    def __init__(self, era: str = "唐宋"):
        self.era = era
        self._rules = ERA_RULES.get(era, EraRules(era=era))

    def set_era(self, era: str) -> None:
        self.era = era
        self._rules = ERA_RULES.get(era, EraRules(era=era))

    def check_object(self, object_name: str) -> List[str]:
        issues = []
        for forbidden in self._rules.forbidden_objects:
            if forbidden in object_name:
                issues.append(f"时代穿帮: '{object_name}' 在{self._rules.era}时期不应出现({forbidden})")
        return issues

    def check_phrase(self, text: str) -> List[str]:
        issues = []
        for forbidden in self._rules.forbidden_phrases:
            if forbidden in text:
                issues.append(f"用语穿帮: '{forbidden}' 在{self._rules.era}时期不应出现")
        return issues

    def validate_text(self, text: str) -> List[str]:
        issues = []
        issues.extend(self.check_phrase(text))
        for obj in self._rules.forbidden_objects:
            if obj in text:
                issues.append(f"时代穿帮: '{obj}' 在{self._rules.era}时期不应出现")
        return issues

    def to_prompt(self) -> str:
        lines = [f"【历史时代约束 -- {self._rules.era}】"]
        if self._rules.dynasties:
            lines.append(f"朝代: {', '.join(self._rules.dynasties)}")
        if self._rules.social_system:
            lines.append(f"制度: {self._rules.social_system}")
        if self._rules.currency:
            lines.append(f"货币: {self._rules.currency}")
        if self._rules.technology_level:
            lines.append(f"技术: {self._rules.technology_level}")
        if self._rules.customs:
            lines.append(f"习俗: {', '.join(self._rules.customs[:5])}")
        if self._rules.forbidden_objects:
            lines.append(f"禁止物品: {', '.join(self._rules.forbidden_objects[:8])}")
        if self._rules.forbidden_phrases:
            lines.append(f"禁止用语: {', '.join(self._rules.forbidden_phrases[:8])}")
        return "\n".join(lines)
