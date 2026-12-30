"""
Behavior Validator — validates chapter output against CharacterBehavior rules.

Checks: speech patterns, decision-model violations, stress-response compliance,
forbidden actions, and growth-rule alignment.
"""

import re
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum

from .character_behavior import CharacterBehavior
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("character.behavior_validator")



class ViolationSeverity(Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass
class BehaviorViolation:
    character_name: str
    severity: str
    category: str
    description: str
    evidence: str = ""
    suggestion: str = ""

    def to_dict(self) -> dict:
        return {
            "character_name": self.character_name,
            "severity": self.severity,
            "category": self.category,
            "description": self.description,
            "evidence": self.evidence,
            "suggestion": self.suggestion,
        }


@dataclass
class BehaviorReport:
    valid: bool
    violations: List[BehaviorViolation] = field(default_factory=list)
    warnings: List[BehaviorViolation] = field(default_factory=list)
    summary: str = ""
    score: float = 100.0

    def to_dict(self) -> dict:
        return {
            "valid": self.valid,
            "violations": [v.to_dict() for v in self.violations],
            "warnings": [w.to_dict() for w in self.warnings],
            "summary": self.summary,
            "score": self.score,
        }


class BehaviorValidator:
    """Validates chapter text against per-character behavior rules."""

    SPEECH_INDICATORS = {
        "curse_probability": {
            "high": ["妈的", "操", "该死", "混蛋", "他妈的", "去死", "滚", "废物"],
            "low": [],
        },
        "explain_reasoning": {
            "high": ["因为", "所以", "逻辑上", "因此", "由此可见", "换言之"],
            "low": [],
        },
        "metaphor_indicators": ["仿佛", "如同", "像是", "好比", "恰似", "犹如", "就像", "如", "似"],
        "emotional_words": {
            "high": ["感到", "觉得", "心痛", "温暖", "冰冷", "压抑", "激动", "感慨"],
            "low": [],
        },
    }

    # Professional identity rules: what professionals MUST do before expressing personality
    PROFESSIONAL_RULES = {
        "法医": {
            "must_terms": ["死亡时间", "创口", "尸斑", "致命伤", "凶器", "痕迹", "DNA", "纤维", "提取", "鉴定"],
            "forbidden_first_response": "在描述专业发现时,第一句话不能是文学比喻(如'伤口如黑玫瑰'),必须先用专业术语陈述事实",
            "example_bad": "伤口如黑玫瑰",
            "example_good": "颈部创口呈撕裂状,疑似倒刺型刀具所致。伤口形态...像一朵黑玫瑰。",
        },
        "刑警": {
            "must_terms": ["证据", "嫌疑", "调查", "监控", "口供", "现场"],
            "forbidden_first_response": "审讯或调查时对话应简洁直接,以获取信息为目标,不应铺垫或绕弯",
        },
    }

    DECISION_KEYWORDS = {
        "truth": ["真相", "事实", "诚实", "隐瞒", "谎言", "欺骗"],
        "friends": ["朋友", "同伴", "伙伴", "保护", "守护"],
        "emotion": ["感受", "心情", "愤怒", "悲伤", "喜悦", "恐惧"],
        "safety": ["安全", "危险", "冒险", "谨慎", "保命", "撤退"],
        "ambition": ["野心", "权力", "地位", "力量", "变强", "晋升"],
        "loyalty": ["忠诚", "背叛", "效忠", "命令", "服从"],
        "survival": ["活命", "生存", "逃", "苟且", "自保"],
        "justice": ["正义", "公平", "公正", "邪恶", "正道"],
        "revenge": ["复仇", "仇恨", "报复", "以牙还牙"],
    }

    def __init__(self, llm_fn=None):
        self._llm_fn = llm_fn

    def validate(
        self,
        chapter_text: str,
        characters: Dict[str, CharacterBehavior],
    ) -> BehaviorReport:
        report = BehaviorReport(valid=True)

        if not chapter_text or not characters:
            return report

        for char_name, behavior in characters.items():
            self._check_forbidden_actions(chapter_text, char_name, behavior, report)
            self._check_professional_identity(chapter_text, char_name, behavior, report)
            self._check_stress_response(chapter_text, char_name, behavior, report)
            self._check_speech_pattern(chapter_text, char_name, behavior, report)
            self._check_decision_model(chapter_text, char_name, behavior, report)

        deductions = {"critical": 25, "high": 10, "medium": 5, "low": 2}
        for v in report.violations:
            report.score -= deductions.get(v.severity, 5)
        for w in report.warnings:
            report.score -= deductions.get(w.severity, 5) * 0.5
        report.score = max(0, min(100, report.score))
        report.valid = len(report.violations) == 0

        parts = []
        if report.violations:
            cats: Dict[str, int] = {}
            for v in report.violations:
                cats[v.category] = cats.get(v.category, 0) + 1
            parts.append(f"{len(report.violations)} violations: " + ", ".join(f"{k}({v})" for k, v in cats.items()))
        if report.warnings:
            parts.append(f"{len(report.warnings)} warnings")
        if not parts:
            parts.append("All characters behave consistently")
        report.summary = "; ".join(parts)
        return report

    async def validate_async(
        self,
        chapter_text: str,
        characters: Dict[str, CharacterBehavior],
        model_config: Optional[Dict[str, Any]] = None,
    ) -> BehaviorReport:
        report = self.validate(chapter_text, characters)
        if self._llm_fn and model_config:
            llm_report = await self._llm_deep_validate(chapter_text, characters, model_config)
            if llm_report:
                for v in llm_report.violations:
                    if not any(e.description == v.description for e in report.violations):
                        report.violations.append(v)
                report.valid = len(report.violations) == 0
        return report

    def _check_forbidden_actions(self, text: str, char_name: str, behavior: CharacterBehavior, report: BehaviorReport) -> None:
        for forbidden in behavior.forbidden_actions:
            if forbidden in text:
                idx = text.find(forbidden)
                ctx = text[max(0, idx - 30):idx + len(forbidden) + 30]
                report.violations.append(BehaviorViolation(
                    character_name=char_name,
                    severity=ViolationSeverity.CRITICAL.value,
                    category="forbidden",
                    description=f"{char_name} performed forbidden action: '{forbidden}'",
                    evidence=ctx.strip(),
                    suggestion=f"Rewrite to avoid '{forbidden}'",
                ))

    def _check_professional_identity(self, text: str, char_name: str, behavior: CharacterBehavior, report: BehaviorReport) -> None:
        """Check professional identity rules: profession overrides personality."""
        prof_id = behavior.professional_identity
        if not prof_id or prof_id not in self.PROFESSIONAL_RULES:
            return

        rules = self.PROFESSIONAL_RULES[prof_id]
        dialogues = self._extract_dialogues(text, char_name)
        if not dialogues:
            return

        # Check: first response to technical findings should be professional, not literary
        joined = " ".join(dialogues)
        metaphor_indicators = self.SPEECH_INDICATORS["metaphor_indicators"]

        for dialogue in dialogues:
            # Check if dialogue contains professional terms
            has_professional = any(term in dialogue for term in rules.get("must_terms", []))

            # If dialogue uses metaphor WITHOUT preceding professional terms
            metaphor_matches = [m for m in metaphor_indicators if m in dialogue]
            if metaphor_matches:
                if not has_professional:
                    # Find the sentence with the metaphor — is it the FIRST description of a finding?
                    sentences = dialogue.replace("!", "。").replace("？", "。").split("。")
                    for sent in sentences:
                        if any(m in sent for m in metaphor_matches):
                            # This sentence is a metaphor-first statement
                            if prof_id == "法医":
                                # Check if it looks like a finding description (contains body parts, evidence words)
                                finding_keywords = ["伤口", "尸斑", "创口", "致命", "血迹", "痕迹", "纤维", "死亡", "伤", "死"]
                                if any(kw in sent for kw in finding_keywords):
                                    report.violations.append(BehaviorViolation(
                                        character_name=char_name,
                                        severity=ViolationSeverity.HIGH.value,
                                        category="professional_identity",
                                        description=f"法医描述专业发现时文学比喻优先于专业术语: '{sent.strip()[:60]}'",
                                        evidence=sent.strip()[:80],
                                        suggestion=f"先用专业术语陈述事实,再用比喻补充。如: '{rules.get('example_good', '')}'",
                                    ))
                            break

    def _check_stress_response(self, text: str, char_name: str, behavior: CharacterBehavior, report: BehaviorReport) -> None:
        sr = behavior.stress_response
        if not sr.behavioral_distortion:
            return

        stress_keywords = ['危机', '死亡', '危险', '紧急', '来不及', '时间紧迫', '绝境', '崩溃', '失控']
        stress_active = any(kw in text for kw in stress_keywords)
        if not stress_active:
            return

        if '简短' in sr.behavioral_distortion or '沉默' in sr.behavioral_distortion:
            if self._avg_sentence_length(text) > 12:
                report.warnings.append(BehaviorViolation(
                    character_name=char_name, severity=ViolationSeverity.MEDIUM.value,
                    category="stress",
                    description=f"Stress active but {char_name} speech not terse enough (distortion: {sr.behavioral_distortion[:40]})",
                    suggestion="Shorten sentences under stress",
                ))

        if sr.regression_target and sr.regression_target not in text:
            report.warnings.append(BehaviorViolation(
                character_name=char_name, severity=ViolationSeverity.LOW.value,
                category="stress",
                description=f"Stress should push {char_name} toward '{sr.regression_target}' but no sign of it",
                suggestion=f"Show regression toward {sr.regression_target}",
            ))

    def _check_speech_pattern(self, text: str, char_name: str, behavior: CharacterBehavior, report: BehaviorReport) -> None:
        sp = behavior.speech_pattern
        dialogues = self._extract_dialogues(text, char_name)
        if not dialogues:
            return
        joined = " ".join(dialogues)

        # Check curse probability
        if sp.curse_probability < 0.1:
            curses = self.SPEECH_INDICATORS["curse_probability"]["high"]
            found = [c for c in curses if c in joined]
            if found:
                report.violations.append(BehaviorViolation(
                    character_name=char_name,
                    severity=ViolationSeverity.MEDIUM.value,
                    category="speech",
                    description=f"Profanity ({', '.join(found)}) but curse_probability={sp.curse_probability}",
                    suggestion="Replace with milder expressions",
                ))

        # Check metaphor frequency (replaces uses_metaphor boolean)
        metaphors = self.SPEECH_INDICATORS["metaphor_indicators"]
        metaphor_count = sum(1 for m in metaphors if m in joined)
        dialogue_count = len(dialogues)
        if dialogue_count > 0:
            actual_freq = metaphor_count / dialogue_count
        else:
            actual_freq = 0

        if sp.metaphor_frequency < 0.3 and actual_freq > 0.6:
            report.violations.append(BehaviorViolation(
                character_name=char_name,
                severity=ViolationSeverity.HIGH.value,
                category="speech",
                description=f"比喻过多: {metaphor_count}/{dialogue_count}段对话含比喻(频率{actual_freq:.0%}),但设定频率仅为{sp.metaphor_frequency:.0%}",
                suggestion=f"减少比喻至约{sp.metaphor_frequency:.0%}的对话",
            ))
        elif sp.metaphor_frequency < 0.5 and actual_freq > 0.8:
            report.warnings.append(BehaviorViolation(
                character_name=char_name,
                severity=ViolationSeverity.MEDIUM.value,
                category="speech",
                description=f"比喻频率偏高: {actual_freq:.0%}(设定{sp.metaphor_frequency:.0%})",
                suggestion="减少比喻密度",
            ))

        # Check explain_reasoning
        if not sp.explain_reasoning:
            explainers = self.SPEECH_INDICATORS["explain_reasoning"]["high"]
            found = [e for e in explainers if e in joined]
            if len(found) >= 3:
                report.warnings.append(BehaviorViolation(
                    character_name=char_name,
                    severity=ViolationSeverity.LOW.value,
                    category="speech",
                    description=f"Explains reasoning but explain_reasoning=False",
                    suggestion="Reduce analytical language",
                ))

    def _check_decision_model(self, text: str, char_name: str, behavior: CharacterBehavior, report: BehaviorReport) -> None:
        dm = behavior.decision_model
        if not dm.priority:
            return

        sr = behavior.stress_response
        if sr.behavioral_distortion and any(kw in text for kw in ['危机', '死亡', '危险', '紧急', '绝境', '崩溃']):
            return

        opposites = {
            "loyalty": ["背叛", "出卖", "背弃"],
            "truth": ["撒谎", "欺骗", "隐瞒"],
            "friends": ["出卖", "伤害", "利用"],
            "justice": ["徇私", "不公", "偏袒"],
        }
        for priority in dm.priority[:3]:
            if priority in opposites:
                for opp in opposites[priority]:
                    if opp in text:
                        idx = text.find(opp)
                        if char_name in text[max(0, idx - 80):idx]:
                            report.warnings.append(BehaviorViolation(
                                character_name=char_name,
                                severity=ViolationSeverity.HIGH.value,
                                category="decision",
                                description=f"Violates top priority '{priority}' with: '{opp}'",
                                evidence=text[max(0, idx - 40):idx + 40].strip(),
                                suggestion=f"Justify the violation or revise to align with '{priority}'",
                            ))

    def _extract_dialogues(self, text: str, char_name: str) -> List[str]:
        dialogues: List[str] = []
        LQ = '“'  # "
        RQ = '”'  # "
        patterns = [
            # Chinese curly quotes: 苏婉清："..."
            rf'{re.escape(char_name)}[^{LQ}{RQ}」\n]*[{LQ}]([^{RQ}]*)[{RQ}]',
            # ASCII double quotes: 苏婉清："..."
            rf'{re.escape(char_name)}[^\"\"」\n]*[\"]([^\"]*)[\"]',
            # Japanese/Chinese corner brackets: 苏婉清：「...」
            rf'{re.escape(char_name)}[^{LQ}{RQ}」\n]*[「]([^」]*)[」]',
        ]
        for pattern in patterns:
            matches = re.findall(pattern, text)
            dialogues.extend(matches)
        return dialogues

    def _avg_sentence_length(self, text: str) -> float:
        sentences = re.split(r'[。！？.!?\n]', text)
        sentences = [s.strip() for s in sentences if s.strip()]
        if not sentences:
            return 0.0
        return sum(len(s) for s in sentences) / len(sentences)

    async def _llm_deep_validate(
        self,
        chapter_text: str,
        characters: Dict[str, CharacterBehavior],
        model_config: Dict[str, Any],
    ) -> Optional[BehaviorReport]:
        char_descriptions = []
        for name, behavior in characters.items():
            char_descriptions.append(f"## {name}\n{behavior.to_prompt()}")

        system = """你是角色行为一致性检查专家。检查章节中角色行为是否与其行为设定一致。

检查维度：
1. forbidden_actions: 角色是否做了设定中绝不会做的事 (critical)
2. speech_pattern: 对话风格是否匹配 (medium)
3. decision_model: 决策是否符合优先级 (high)
4. stress_response: 压力场景下行为是否按规则扭曲 (high)

返回JSON：
{"violations": [{"character_name":"...","severity":"...","category":"...","description":"...","evidence":"...","suggestion":"..."}],
 "warnings": []}"""

        user = f"""角色行为设定：
{chr(10).join(char_descriptions)}

章节内容：
{chapter_text[:4000]}

请检查角色行为与设定的偏差。"""

        try:
            from ..core.llm import complete
            response = complete(
                system=system, user=user,
                provider=model_config.get("provider", "openai_compatible"),
                api_key=model_config.get("api_key", ""),
                base_url=model_config.get("base_url", ""),
                model=model_config.get("model", "gpt-4o-mini"),
                temperature=0.2,
                proxy=model_config.get("proxy", ""),
            )
            from ..core.json_utils import extract_json
            data = extract_json(response)
            if not data:
                return None

            report = BehaviorReport(valid=True)
            for v_data in data.get("violations", []):
                report.violations.append(BehaviorViolation(
                    character_name=v_data.get("character_name", ""),
                    severity=v_data.get("severity", "medium"),
                    category=v_data.get("category", "unknown"),
                    description=v_data.get("description", ""),
                    evidence=v_data.get("evidence", ""),
                    suggestion=v_data.get("suggestion", ""),
                ))
            for w_data in data.get("warnings", []):
                report.warnings.append(BehaviorViolation(
                    character_name=w_data.get("character_name", ""),
                    severity=w_data.get("severity", "low"),
                    category=w_data.get("category", "unknown"),
                    description=w_data.get("description", ""),
                    evidence=w_data.get("evidence", ""),
                    suggestion=w_data.get("suggestion", ""),
                ))
            report.valid = len(report.violations) == 0
            return report
        except Exception as e:
            _logger.error(f"LLM validation failed: {e}")
            return None
