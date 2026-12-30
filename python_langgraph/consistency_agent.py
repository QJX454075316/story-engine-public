"""
Consistency Agent - 一致性检查 Agent
检查章节内容与设定的一致性，发现问题并提出修改建议
"""

import asyncio
import inspect
import re
import json
from typing import Awaitable, Callable, Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
from .core.logger import get_logger as _get_logger
_logger = _get_logger("consistency_agent")


from .core.llm import async_complete
from .character.behavior_validator import BehaviorValidator, BehaviorReport
from . import numeric_drift


class ConsistencyIssueType(Enum):
    """一致性问题类型"""
    CHARACTER_NAME = "character_name"       # 角色名称不一致
    CHARACTER_TRAIT = "character_trait"     # 角色特征不一致
    CHARACTER_ABILITY = "character_ability"  # 角色能力不一致
    CHARACTER_RELATION = "character_relation"  # 角色关系不一致
    WORLD_RULE = "world_rule"               # 世界观规则违反
    TIME_ORDER = "time_order"               # 时间顺序错误
    LOCATION = "location"                   # 地点不一致
    PLOT_HOLE = "plot_hole"                 # 剧情漏洞
    LOGIC_ERROR = "logic_error"             # 逻辑错误
    STYLE_INCONSISTENCY = "style_inconsistency"  # 文风不一致
    NUMERIC_DRIFT = "numeric_drift"         # 数字与事实账本对不上


@dataclass
class ConsistencyIssue:
    """一致性问题"""
    type: str
    severity: str              # low, medium, high, critical
    description: str
    location: str = ""         # 问题位置（段落/句子）
    suggestion: str = ""       # 修改建议
    related_entity: str = ""   # 相关实体（角色/地点等）
    subtype: str = ""          # 细分类型（numeric_drift 用：future_date / retired_value 等）

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "type": self.type,
            "severity": self.severity,
            "description": self.description,
            "location": self.location,
            "suggestion": self.suggestion,
            "related_entity": self.related_entity,
        }
        if self.subtype:
            data["subtype"] = self.subtype
        return data


@dataclass
class ConsistencyReport:
    """一致性检查报告"""
    valid: bool
    issues: List[ConsistencyIssue] = field(default_factory=list)
    warnings: List[ConsistencyIssue] = field(default_factory=list)
    summary: str = ""
    score: float = 100.0       # 一致性评分 0-100

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "issues": [i.to_dict() for i in self.issues],
            "warnings": [w.to_dict() for w in self.warnings],
            "summary": self.summary,
            "score": self.score,
        }


class ConsistencyAgent:
    """
    一致性检查 Agent

    职责：
    1. 检查角色设定一致性
    2. 检查世界观规则一致性
    3. 检查时间线一致性
    4. 检查剧情逻辑一致性
    5. 数字对账（日期/金额/时刻 vs .novel/facts.json 事实账本）
    6. 提出修改建议
    """

    # 检查规则配置
    CHECK_CONFIG = {
        "character_name": {"severity": "high", "priority": 1},
        "character_trait": {"severity": "medium", "priority": 2},
        "character_ability": {"severity": "high", "priority": 1},
        "character_relation": {"severity": "medium", "priority": 2},
        "world_rule": {"severity": "critical", "priority": 0},
        "time_order": {"severity": "high", "priority": 1},
        "location": {"severity": "medium", "priority": 2},
        "plot_hole": {"severity": "high", "priority": 1},
        "logic_error": {"severity": "high", "priority": 1},
        "style_inconsistency": {"severity": "low", "priority": 3},
        # 具体严重度由 subtype 决定（future_date=high、retired_value=medium…），
        # 这里登记的是该维度的默认档位。
        "numeric_drift": {"severity": "high", "priority": 1},
    }

    def __init__(
        self,
        model_config: Optional[Dict[str, Any]] = None,
        async_llm_fn: Optional[Callable[[str, str], Awaitable[str]]] = None,
    ):
        self.model_config = model_config or {}
        self.async_llm_fn = async_llm_fn
        self._character_data: Dict[str, Any] = {}
        self._worldview_data: Dict[str, Any] = {}
        self._timeline_data: List[Dict[str, Any]] = []
        self._facts_data: Dict[str, Any] = {}
        self._behavior_validator: Optional[BehaviorValidator] = None
        self._character_behaviors: Dict[str, Any] = {}

    def load_characters(self, characters_data: Dict[str, Any]) -> None:
        """加载角色数据"""
        self._character_data = characters_data
        _logger.info(f"Loaded characters: {len(characters_data)}")

    def load_worldview(self, worldview_data: Dict[str, Any]) -> None:
        """加载世界观数据"""
        self._worldview_data = worldview_data
        _logger.info(f"Loaded worldview")

    def load_timeline(self, timeline_data: List[Dict[str, Any]]) -> None:
        """加载时间线数据"""
        self._timeline_data = timeline_data
        _logger.info(f"Loaded timeline: {len(timeline_data)} events")

    def load_facts(self, facts_data: Optional[Dict[str, Any]]) -> None:
        """加载事实账本（.novel/facts.json）。传 None / 空 dict 即关闭数字对账。"""
        self._facts_data = facts_data if isinstance(facts_data, dict) else {}
        if self._facts_data:
            _logger.info(
                "Loaded facts: money=%s dates=%s times=%s",
                len(self._facts_data.get("money") or []),
                len(self._facts_data.get("dates") or []),
                len(self._facts_data.get("times") or []),
            )

    async def check(
        self,
        chapter: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> ConsistencyReport:
        """
        检查章节一致性

        Args:
            chapter: 章节内容
            context: 额外上下文（角色、世界观等）

        Returns:
            ConsistencyReport 检查报告
        """
        context = context or {}
        issues = []
        warnings = []

        (
            char_issues,
            world_issues,
            time_issues,
            llm_issues,
            behavior_issues,
            numeric_issues,
        ) = await asyncio.gather(
            asyncio.to_thread(self._check_character_consistency, chapter, context),
            asyncio.to_thread(self._check_world_consistency, chapter, context),
            asyncio.to_thread(self._check_timeline_consistency, chapter, context),
            self._llm_deep_check(chapter, context),
            asyncio.to_thread(self._check_behavior_consistency, chapter, context),
            asyncio.to_thread(self._check_numeric_drift, chapter, context),
        )
        issues.extend(char_issues)
        issues.extend(world_issues)
        issues.extend(time_issues)
        issues.extend(llm_issues)
        issues.extend(behavior_issues)
        issues.extend(numeric_issues)

        # 6. 计算一致性评分
        score = self._calculate_score(issues, warnings)

        # 6. 生成摘要
        summary = self._generate_summary(issues, warnings)

        return ConsistencyReport(
            valid=len(issues) == 0,
            issues=issues,
            warnings=warnings,
            summary=summary,
            score=score,
        )

    def _check_character_consistency(
        self,
        chapter: str,
        context: Dict[str, Any],
    ) -> List[ConsistencyIssue]:
        """检查角色一致性"""
        issues = []
        characters = context.get("roles", self._character_data)

        if not characters:
            return issues

        # 解析角色数据
        char_names = []
        char_traits = {}

        if isinstance(characters, str):
            # 尝试解析字符串格式
            lines = characters.split("\n")
            for line in lines:
                if "姓名" in line or "名字" in line:
                    match = re.search(r"[:：]\s*(\S+)", line)
                    if match:
                        char_names.append(match.group(1))
        elif isinstance(characters, dict):
            for char_id, char_data in characters.items():
                if isinstance(char_data, dict):
                    # 真实角色文件是 {id: {"static": {"name": ..., "personality_profile": {...}}}}
                    # （见 core/storage 的 init_work_folder）。此前只读顶层 "name"，取不到就退化
                    # 成 char_id，导致名字检查在真实作品上全程空转——永远只拿到 "char_xxx"。
                    static = char_data.get("static") if isinstance(char_data.get("static"), dict) else {}
                    name = char_data.get("name") or static.get("name") or char_id
                    profile = static.get("personality_profile") if isinstance(
                        static.get("personality_profile"), dict) else {}
                    char_names.append(name)
                    char_traits[name] = {
                        "traits": char_data.get("traits") or profile.get("traits") or [],
                        "abilities": char_data.get("abilities") or static.get("abilities") or [],
                        "relations": char_data.get("relations") or static.get("relationships") or {},
                    }

        # 检查角色名称
        for char_name in char_names:
            # 检查是否有变体名称
            variants = self._find_name_variants(chapter, char_name)
            if len(variants) > 1:
                issues.append(ConsistencyIssue(
                    type=ConsistencyIssueType.CHARACTER_NAME.value,
                    severity="medium",
                    description=f"角色 '{char_name}' 有多种称呼：{', '.join(variants)}",
                    suggestion=f"统一使用 '{char_name}' 或保持称呼一致性",
                    related_entity=char_name,
                ))

        # 检查角色特征
        # 特征矛盾词对：键为特征，值为与之矛盾的描述关键词
        trait_contradictions = {
            "勇敢": ["胆小", "畏缩", "退缩", "害怕", "恐惧", "发抖"],
            "胆小": ["勇敢", "无畏", "毫不畏惧", "挺身而出"],
            "善良": ["残忍", "冷酷", "无情", "狠毒", "嗜杀"],
            "残忍": ["善良", "仁慈", "心软", "怜悯"],
            "诚实": ["撒谎", "欺骗", "说谎", "虚伪"],
            "忠诚": ["背叛", "出卖", "背弃", "变节"],
            "冷静": ["冲动", "激动", "失控", "暴怒"],
            "热情": ["冷漠", "冷淡", "漠不关心"],
            "正直": ["腐败", "贪污", "徇私", "枉法"],
            "慷慨": ["吝啬", "小气", "斤斤计较"],
            "勤奋": ["懒惰", "懈怠", "偷懒"],
            "谦虚": ["傲慢", "自负", "狂妄", "目中无人"],
        }

        for char_name, char_info in char_traits.items():
            if char_name in chapter:
                trait_list = char_info.get("traits", [])
                for trait in trait_list:
                    contradictions = trait_contradictions.get(trait, [])
                    for contradiction in contradictions:
                        if contradiction in chapter:
                            # 检查是否有合理的转变解释
                            explanation_keywords = ["但是", "然而", "不过", "却", "虽然", "突然", "渐渐地", "开始变得"]
                            # 查找矛盾词附近的上下文
                            idx = chapter.find(contradiction)
                            if idx >= 0:
                                context_window = chapter[max(0, idx - 50):idx + 50]
                                has_explanation = any(exp in context_window for exp in explanation_keywords)
                                if not has_explanation:
                                    issues.append(ConsistencyIssue(
                                        type=ConsistencyIssueType.CHARACTER_TRAIT.value,
                                        severity="medium",
                                        description=f"角色 '{char_name}' 的特征 '{trait}' 与章节中的 '{contradiction}' 行为矛盾",
                                        location=f"附近: ...{context_window.strip()}...",
                                        suggestion=f"添加角色转变的动机解释，或修改行为以符合 '{trait}' 特征",
                                        related_entity=char_name,
                                    ))

        return issues

    def _find_name_variants(self, text: str, name: str) -> List[str]:
        """查找名称变体"""
        variants = [name]

        # 检查常见的称呼变体
        patterns = [
            name,
            name[0] + "某",  # 如 "叶某"
            "小" + name[0],  # 如 "小叶"
            name + "哥",
            name + "姐",
        ]

        for pattern in patterns:
            if pattern in text and pattern not in variants:
                variants.append(pattern)

        return variants

    def _check_world_consistency(
        self,
        chapter: str,
        context: Dict[str, Any],
    ) -> List[ConsistencyIssue]:
        """检查世界观一致性"""
        issues = []
        worldview = context.get("worldview", self._worldview_data)

        if not worldview:
            return issues

        # 解析禁忌
        taboos = []
        if isinstance(worldview, str):
            taboo_match = re.search(r"禁忌[:：]\s*(.+)", worldview)
            if taboo_match:
                taboos = taboo_match.group(1).split(",")
        elif isinstance(worldview, dict):
            taboos = worldview.get("taboos", [])

        # 检查是否违反禁忌
        for taboo in taboos:
            taboo = taboo.strip()
            if taboo and taboo in chapter:
                issues.append(ConsistencyIssue(
                    type=ConsistencyIssueType.WORLD_RULE.value,
                    severity="critical",
                    description=f"章节内容可能违反世界禁忌：'{taboo}'",
                    suggestion=f"检查是否需要解释或修改以符合世界观设定",
                    related_entity=taboo,
                ))

        # 检查力量体系
        power_system = ""
        if isinstance(worldview, str):
            power_match = re.search(r"力量体系[:：]\s*(.+)", worldview)
            if power_match:
                power_system = power_match.group(1)
        elif isinstance(worldview, dict):
            power_system = worldview.get("power_system", {}).get("description", "")

        if power_system:
            # 检查是否有超出力量体系的描述
            pass

        return issues

    def _check_timeline_consistency(
        self,
        chapter: str,
        context: Dict[str, Any],
    ) -> List[ConsistencyIssue]:
        """检查时间线一致性"""
        issues = []
        timeline = context.get("timeline", self._timeline_data)

        if not timeline:
            return issues

        # 提取章节中的时间标记
        time_patterns = [
            r"第\s*\d+\s*天",
            r"\d+\s*月\s*\d+\s*日",
            r"三天后",
            r"一周后",
            r"一个月后",
        ]

        mentioned_times = []
        for pattern in time_patterns:
            matches = re.findall(pattern, chapter)
            mentioned_times.extend(matches)

        # 检查时间顺序是否合理
        # 简化实现：只检查是否有时间标记
        if not mentioned_times:
            warnings = []  # 不作为错误，只是可能缺少时间标记

        return issues

    def _check_numeric_drift(
        self,
        chapter: str,
        context: Dict[str, Any],
    ) -> List[ConsistencyIssue]:
        """数字对账：正文里的日期/金额/时刻 vs 事实账本。

        为什么单开一路：上面三类检查都只看「文字像不像」，一个字都不看数字。
        第 2 章写「到家十一点四十」、第 4 章写「二十三点四十七出楼」，两句话
        各自通顺，规则全都放行，读者一算就穿帮。

        账本来自 `.novel/facts.json`（`context["facts"]` 或 `load_facts` 注入）。
        **没有账本就直接返回空列表**——不猜、不误报，也不假装查过。
        """
        facts = context.get("facts", self._facts_data)
        if not isinstance(facts, dict) or not facts:
            return []

        chapter_order = context.get("chapter_order")
        try:
            order = int(chapter_order) if chapter_order is not None else None
        except (TypeError, ValueError):
            order = None

        issues: List[ConsistencyIssue] = []
        for item in numeric_drift.check_numeric_drift(chapter, facts, order):
            issues.append(ConsistencyIssue(
                type=ConsistencyIssueType.NUMERIC_DRIFT.value,
                severity=item.get("severity", "medium"),
                description=item.get("description", ""),
                location=item.get("location", ""),
                suggestion=item.get("suggestion", ""),
                related_entity=item.get("related_entity", ""),
                subtype=item.get("subtype", ""),
            ))
        return issues

    def _llm_available(self) -> bool:
        """是否具备调用 LLM 的条件（注入的函数，或配置里带了密钥）。"""
        if self.async_llm_fn is not None:
            return True
        cfg = self.model_config or {}
        return bool(cfg.get("api_key") or cfg.get("apiKey"))

    async def _llm_deep_check(
        self,
        chapter: str,
        context: Dict[str, Any],
    ) -> List[ConsistencyIssue]:
        """使用 LLM 进行深度一致性检查"""
        issues = []

        # 没有注入 LLM、也没有配置密钥时直接跳过。
        # 此前无守卫会拿空 api_key 打网络，调用方（CLI / MCP / 无网络的纯规则
        # 场景）会卡在超时重试上，而不是优雅地降级为纯规则检查。
        if not self._llm_available():
            _logger.debug("No LLM configured; skipping deep consistency check")
            return issues

        # 构建检查提示
        characters = context.get("roles", "")
        worldview = context.get("worldview", "")
        timeline = context.get("timeline", "")

        system_prompt = """你是小说一致性检查专家。请检查章节内容与设定的一致性。

检查维度：
1. 角色一致性：姓名、性格、能力、关系是否与设定一致
2. 世界观一致性：是否违反世界观规则（禁忌、力量体系等）
3. 时间线一致性：时间顺序是否合理
4. 剧情逻辑：是否有逻辑漏洞或矛盾

输出格式（JSON）：
{
  "issues": [
    {
      "type": "问题类型",
      "severity": "严重程度(low/medium/high/critical)",
      "description": "问题描述",
      "location": "问题位置",
      "suggestion": "修改建议"
    }
  ]
}

如果没有问题，返回 {"issues": []}"""

        user_prompt = f"""【角色设定】
{characters if characters else "未提供"}

【世界观设定】
{worldview if worldview else "未提供"}

【时间线】
{timeline if timeline else "未提供"}

【章节内容】
{chapter[:2000]}  # 限制长度

请检查上述章节与设定的一致性。"""

        try:
            response = await self._call_llm_async(system_prompt, user_prompt)

            # 解析响应
            data = self._extract_json(response)
            if data:
                for issue_data in data.get("issues", []):
                    issues.append(ConsistencyIssue(
                        type=issue_data.get("type", ""),
                        severity=issue_data.get("severity", "medium"),
                        description=issue_data.get("description", ""),
                        location=issue_data.get("location", ""),
                        suggestion=issue_data.get("suggestion", ""),
                    ))

        except Exception as e:
            _logger.error(f"LLM check error: {e}")

        return issues

    async def _call_llm_async(self, system_prompt: str, user_prompt: str) -> str:
        """Call the injected async LLM, or the core async client when standalone."""
        if self.async_llm_fn:
            sig = inspect.signature(self.async_llm_fn)
            if len(sig.parameters) >= 2:
                return await self.async_llm_fn(system_prompt, user_prompt)
            return await self.async_llm_fn(f"{system_prompt}\n\n{user_prompt}")  # type: ignore[misc]

        return await async_complete(
            system=system_prompt,
            user=user_prompt,
            provider=self.model_config.get("provider", "openai_compatible"),
            api_key=self.model_config.get("api_key", ""),
            base_url=self.model_config.get("base_url", ""),
            model=self.model_config.get("model", "gpt-4o-mini"),
            chat_path=self.model_config.get("chat_path", ""),
            anthropic_version=self.model_config.get("anthropic_version", "2023-06-01"),
            temperature=0.3,
            proxy=self.model_config.get("proxy", ""),
        )

    def _extract_json(self, text: str) -> Optional[Dict[str, Any]]:
        from .core.json_utils import extract_json
        return extract_json(text)

    def _calculate_score(
        self,
        issues: List[ConsistencyIssue],
        warnings: List[ConsistencyIssue],
    ) -> float:
        """计算一致性评分"""
        score = 100.0

        # 根据问题严重程度扣分
        severity_scores = {
            "critical": 20,
            "high": 10,
            "medium": 5,
            "low": 2,
        }

        for issue in issues:
            score -= severity_scores.get(issue.severity, 5)

        for warning in warnings:
            score -= severity_scores.get(warning.severity, 5) * 0.5

        return max(0, min(100, score))

    def _generate_summary(
        self,
        issues: List[ConsistencyIssue],
        warnings: List[ConsistencyIssue],
    ) -> str:
        """生成检查摘要"""
        if not issues and not warnings:
            return "章节内容与设定完全一致，未发现问题。"

        summary_parts = []

        # 按类型统计问题
        issue_counts = {}
        for issue in issues:
            issue_counts[issue.type] = issue_counts.get(issue.type, 0) + 1

        if issue_counts:
            summary_parts.append(f"发现 {len(issues)} 个问题：")
            for type_name, count in issue_counts.items():
                summary_parts.append(f"  - {type_name}: {count} 个")

        if warnings:
            summary_parts.append(f"发现 {len(warnings)} 个警告")

        return "\n".join(summary_parts)

    def set_behavior_validator(self, validator: BehaviorValidator, behaviors: Dict[str, Any] = None) -> None:
        """注入行为验证器和角色行为数据 (Character-Driven v2)."""
        self._behavior_validator = validator
        if behaviors:
            self._character_behaviors = behaviors

    def _check_behavior_consistency(
        self,
        chapter: str,
        context: Dict[str, Any],
    ) -> List[ConsistencyIssue]:
        """检查角色行为一致性 (Character-Driven v2)."""
        if not self._behavior_validator or not self._character_behaviors:
            return []

        try:
            report = self._behavior_validator.validate(chapter, self._character_behaviors)
            issues = []
            for v in report.violations:
                issues.append(ConsistencyIssue(
                    type=ConsistencyIssueType.CHARACTER_ABILITY.value if v.category == "forbidden" else ConsistencyIssueType.CHARACTER_RELATION.value,
                    severity=v.severity,
                    description=f"[{v.category}] {v.character_name}: {v.description}",
                    suggestion=v.suggestion,
                    related_entity=v.character_name,
                ))
            for w in report.warnings:
                issues.append(ConsistencyIssue(
                    type=ConsistencyIssueType.CHARACTER_ABILITY.value,
                    severity="low",
                    description=f"[{w.category}] {w.character_name}: {w.description}",
                    suggestion=w.suggestion,
                    related_entity=w.character_name,
                ))
            return issues
        except Exception as e:
            _logger.error(f"Behavior check failed: {e}")
            return []

    def quick_check(self, chapter: str, context: Dict[str, Any]) -> List[str]:
        """
        快速检查（不使用 LLM）

        Returns:
            问题描述列表
        """
        issues = []

        # 只进行规则检查
        char_issues = self._check_character_consistency(chapter, context)
        world_issues = self._check_world_consistency(chapter, context)
        numeric_issues = self._check_numeric_drift(chapter, context)

        for issue in char_issues + world_issues + numeric_issues:
            if issue.severity in ["high", "critical"]:
                issues.append(issue.description)

        return issues
