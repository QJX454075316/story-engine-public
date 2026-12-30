"""Rule-based humanization check for generated prose."""

import re
from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class HumanizationIssue:
    type: str
    severity: str
    description: str
    suggestion: str = ""
    count: int = 0


@dataclass
class HumanizationResult:
    score: int = 100
    issues: List[HumanizationIssue] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.score >= 80 and not any(i.severity in ("critical", "high") for i in self.issues)

    @property
    def needs_refine(self) -> bool:
        return self.score < 80 or bool(self.issues)

    def to_dict(self) -> Dict:
        return {
            "score": self.score,
            "passed": self.passed,
            "needs_refine": self.needs_refine,
            "issues": [i.__dict__ for i in self.issues],
        }


class HumanizationCheck:
    """Detect planning traces, weak character presence, and over-technical prose."""

    ABSTRACT_PHRASES = [
        "轮廓浮现", "基石", "裂痕", "阴影笼罩", "坍缩", "转化为",
        "降维打击", "无法回避", "命运", "真相拼图", "危机瞬间",
        "压迫感", "情绪", "信任", "背叛", "高层介入", "职业危机",
    ]
    HUMAN_MARKERS = [
        "手", "指尖", "喉咙", "呼吸", "背脊", "眼", "肩", "唇",
        "停", "握", "攥", "松开", "抬头", "回头", "咬", "想起",
        "记得", "那年", "小时候", "父亲曾", "母亲曾", "笑着说",
        "“", "”", "：",
    ]
    TECH_TERMS = [
        "扇区", "覆写", "索引", "底层日志", "分区块", "IP", "数据库",
        "恢复指令", "统一社会信用代码", "企业统一社会信用代码", "代码",
        "系统日志", "归档系统", "加密", "隐藏目录",
    ]
    # Recurring physical-reaction clichés that read as filler when repeated
    # within a single chapter (test9: 瞳孔骤然收缩 ×11, 手指无意识 ×9).
    FORMULAIC_TICS = [
        "瞳孔骤然收缩", "手指无意识", "没有回头", "没有回答", "嘴角勾起",
        "深吸一口气", "攥紧拳头", "眯起眼睛", "指节泛白", "喉头滚动",
    ]
    META_PATTERNS = [
        r"第[一二三四五六七八九十百零两\d]+章",
        r"本章", r"上一章", r"下一章", r"读者", r"伏笔", r"埋下悬念",
    ]

    def inspect(self, text: str) -> HumanizationResult:
        text = text or ""
        issues: List[HumanizationIssue] = []
        length = max(len(text), 1)

        abstract_count = sum(text.count(p) for p in self.ABSTRACT_PHRASES)
        if abstract_count >= max(6, length // 1500):
            issues.append(HumanizationIssue(
                type="abstract_summary",
                severity="high",
                description=f"抽象总结句偏多({abstract_count}处)，规划痕迹重",
                suggestion="删除概念化判断，改用动作、物件、停顿、对话或记忆呈现",
                count=abstract_count,
            ))

        tech_count = sum(text.count(t) for t in self.TECH_TERMS)
        if tech_count >= max(8, length // 1200):
            issues.append(HumanizationIssue(
                type="technical_density",
                severity="medium",
                description=f"技术名词密度偏高({tech_count}处)",
                suggestion="把技术解释转成读者可感知的剧情压力",
                count=tech_count,
            ))

        quote_issue = self._quote_style_issue(text)
        if quote_issue:
            issues.append(quote_issue)

        meta_count = self._meta_narration_count(text)
        if meta_count:
            issues.append(HumanizationIssue(
                type="meta_narration",
                severity="high",
                description=f"正文出现元叙述/章节交叉引用({meta_count}处)",
                suggestion="删除“第N章/本章/读者/伏笔”类叙述者视角文字，改为角色视角的回忆或感知",
                count=meta_count,
            ))

        tic_hits = {t: text.count(t) for t in self.FORMULAIC_TICS if text.count(t) >= 5}
        if tic_hits:
            worst = max(tic_hits.items(), key=lambda kv: kv[1])
            issues.append(HumanizationIssue(
                type="formulaic_repetition",
                severity="medium",
                description=f"同一反应套话重复过多（如「{worst[0]}」×{worst[1]}）",
                suggestion="同一生理反应每章最多出现两次，改用角色独有的动作或记忆",
                count=sum(tic_hits.values()),
            ))

        if self._dialogue_sparse(text):
            issues.append(HumanizationIssue(
                type="dialogue_sparse",
                severity="medium",
                description="长段正文缺少对话或人物声音，角色存在感偏弱",
                suggestion="加入短对话、未说出口的反应或角色独有表达，不要只推进事件",
                count=0,
            ))

        if self._weak_ending(text):
            issues.append(HumanizationIssue(
                type="weak_chapter_ending",
                severity="low",
                description="章节结尾可能过于概括或套话",
                suggestion="用具体物件、动作、发现或一句有余味的话收束章节",
                count=1,
            ))

        weak_windows = self._weak_human_windows(text)
        if weak_windows:
            issues.append(HumanizationIssue(
                type="weak_character_presence",
                severity="high" if len(weak_windows) >= 2 else "medium",
                description=f"{len(weak_windows)}个长段缺少人物动作/记忆/对话",
                suggestion="每个重大揭示后补角色动作、生理反应、具体记忆或有潜台词的对话",
                count=len(weak_windows),
            ))

        score = 100
        for issue in issues:
            score -= {"critical": 25, "high": 16, "medium": 9, "low": 4}.get(issue.severity, 6)
        return HumanizationResult(score=max(0, score), issues=issues)

    def build_context(self, result: HumanizationResult) -> str:
        if not result.issues:
            return ""
        lines = ["【Humanization Check — 去规划痕迹/人物化修复】"]
        for issue in result.issues:
            lines.append(f"- [{issue.type}] {issue.description}")
            if issue.suggestion:
                lines.append(f"  建议：{issue.suggestion}")
        lines.append("")
        lines.append("修复要求：")
        lines.append("1. 不改变剧情事件和线索顺序。")
        lines.append("2. 删除或弱化抽象总结句，让读者通过动作、物件、停顿、对话自行感受。")
        lines.append("3. 每个重要揭示后增加角色具体反应，例如手势、呼吸、走神、旧记忆或一句短对话。")
        lines.append("4. 技术解释只保留必要信息，其余改成画面化压力。")
        lines.append("5. 长章节必须保留人物声音：短对话、内心停顿或独特表达至少出现一种。")
        return "\n".join(lines)

    def _weak_human_windows(self, text: str) -> List[str]:
        paragraphs = [p.strip() for p in re.split(r"\n+", text) if p.strip()]
        chunks = paragraphs if paragraphs else [text]
        weak = []
        for chunk in chunks:
            if len(chunk) < 450:
                continue
            if not any(marker in chunk for marker in self.HUMAN_MARKERS):
                weak.append(chunk[:80])
        return weak

    def _dialogue_sparse(self, text: str) -> bool:
        if len(text or "") < 1600:
            return False
        quote_count = text.count("“") + text.count("”") + text.count('"')
        colon_dialogue = len(re.findall(r"(^|\n)\s*[^。\n]{1,12}[：:]", text))
        return quote_count + colon_dialogue < max(2, len(text) // 1500)

    def _quote_style_issue(self, text: str):
        """Chinese prose must use fullwidth “” consistently; ASCII or corner
        quotes (or a mix) mean the dialogue system drifted between chapters."""
        full = text.count("“")
        ascii_q = text.count('"')
        corner = text.count("「")
        styles = sum(1 for c in (full, ascii_q, corner) if c >= 4)
        if ascii_q >= 6 or styles >= 2:
            detail = f"全角“”×{full}，半角\"×{ascii_q}，「」×{corner}"
            return HumanizationIssue(
                type="mixed_quote_style",
                severity="high",
                description=f"引号体系不统一（{detail}）",
                suggestion="对话统一使用全角引号“”，禁止半角引号和「」",
                count=ascii_q + corner,
            )
        return None

    def _meta_narration_count(self, text: str) -> int:
        body = text.split("\n", 1)[1] if "\n" in text else text
        count = 0
        for pat in self.META_PATTERNS:
            count += len(re.findall(pat, body))
        return count

    def _weak_ending(self, text: str) -> bool:
        clean = (text or "").strip()
        if len(clean) < 1200:
            return False
        tail = clean[-160:]
        weak_phrases = ["一切才刚刚开始", "新的危机正在到来", "命运的齿轮开始转动"]
        return any(phrase in tail for phrase in weak_phrases)
