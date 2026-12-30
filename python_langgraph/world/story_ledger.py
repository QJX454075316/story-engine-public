"""M2 全书叙事账本（Story Ledger）——跨章状态的载体。

test12 根因 B：章为单位的管线只有一跳记忆，即兴伏笔（ch7"待并入名单"）
传一跳就沉底、倒计时数值跨章无载体（ch6→7 不减反增）、时间体系两张皮。
本模块提供 promises / numeric_states / time_system 三张表的读写、
登记校验与上下文渲染。文件 .novel/story_ledger.json，原子写。
"""

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

LEDGER_FILE = "story_ledger.json"
PROMISE_KINDS = ("hook", "mystery", "deadline")
PROMISE_STATUSES = ("open", "resolved", "deliberately_open")
MAX_PROMISES_PER_CHAPTER = 5
MAX_NUMERIC_PER_CHAPTER = 6
# 回收审计兜底：每章最多采纳的审计回收数（test13 实证写手 12 章零申报
# resolved_promises，注入链路完整也压不动——回收侧必须有管线兜底）
MAX_AUDIT_PER_CHAPTER = 5


def _ledger_path(work_path) -> Path:
    return Path(work_path) / ".novel" / LEDGER_FILE


class StoryLedger:
    def __init__(self, data: Optional[Dict[str, Any]] = None):
        data = data or {}
        self.promises: List[Dict[str, Any]] = list(data.get("promises") or [])
        self.numeric_states: Dict[str, Dict[str, Any]] = dict(data.get("numeric_states") or {})
        self.time_system: str = str(data.get("time_system") or "")

    # ---- io ----
    @classmethod
    def load(cls, work_path) -> "StoryLedger":
        p = _ledger_path(work_path)
        if not p.exists():
            return cls()
        try:
            return cls(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            return cls()

    def save(self, work_path) -> None:
        p = _ledger_path(work_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({
            "promises": self.promises,
            "numeric_states": self.numeric_states,
            "time_system": self.time_system,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)

    # ---- registration ----
    def register_chapter(
        self,
        chapter_id: int,
        new_promises: Optional[List[Dict[str, Any]]] = None,
        resolved_promises: Optional[List[str]] = None,
        numeric_updates: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """登记一章的申报，返回 issues（数值倒退等为 blocker 级）。"""
        issues: List[Dict[str, Any]] = []
        chapter_id = int(chapter_id or 0)

        for item in (new_promises or [])[:MAX_PROMISES_PER_CHAPTER]:
            if not isinstance(item, dict):
                continue
            text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
            if len(text) < 6:
                continue
            if any(p["text"] == text for p in self.promises):
                continue
            kind = str(item.get("kind") or "hook").strip()
            self.promises.append({
                "id": f"P{chapter_id}-{len(self.promises) + 1}",
                "chapter_introduced": chapter_id,
                "text": text[:120],
                "kind": kind if kind in PROMISE_KINDS else "hook",
                "status": "open",
                "resolved_chapter": None,
            })

        for ref in (resolved_promises or []):
            ref = re.sub(r"\s+", " ", str(ref or "")).strip()
            if not ref:
                continue
            for p in self.promises:
                if p["status"] != "open":
                    continue
                if p["id"] == ref or ref in p["text"] or p["text"] in ref:
                    p["status"] = "resolved"
                    p["resolved_chapter"] = chapter_id
                    break

        for item in (numeric_updates or [])[:MAX_NUMERIC_PER_CHAPTER]:
            if not isinstance(item, dict):
                continue
            key = re.sub(r"\s+", " ", str(item.get("key") or "")).strip()[:40]
            value = str(item.get("value") or "").strip()[:20]
            if not key or not value:
                continue
            prev = self.numeric_states.get(key)
            direction = str(
                item.get("direction") or (prev or {}).get("direction") or "free"
            ).strip()
            if prev and direction in ("down", "up"):
                cmp = _compare_values(prev.get("value", ""), value)
                if cmp is not None and (
                    (direction == "down" and cmp > 0)
                    or (direction == "up" and cmp < 0)
                ):
                    issues.append({
                        "code": "numeric_state_regression",
                        "severity": "blocker",
                        "key": key,
                        "message": (
                            f"数值状态「{key}」违反方向约束：第{prev.get('chapter')}章为"
                            f" {prev.get('value')}，本章写成 {value}（约束 {direction}）"
                        ),
                    })
            self.numeric_states[key] = {
                "value": value, "chapter": chapter_id, "direction": direction,
            }
        return issues

    # ---- audit fallback ----
    def audit_resolve(
        self,
        chapter_id: int,
        resolutions: List[Dict[str, Any]],
        content: str,
    ) -> List[str]:
        """回收审计兜底的落账。fail-closed：证据句必须逐字出现在正文里
        （空白归一后子串匹配），且只接受早于本章埋设的 open 伏笔——
        本章 suspense 派生的伏笔不允许被自己的原句秒关。返回采纳的 id。
        """
        chapter_id = int(chapter_id or 0)
        normalized = re.sub(r"\s+", "", str(content or ""))
        applied: List[str] = []
        for item in (resolutions or [])[:MAX_AUDIT_PER_CHAPTER * 2]:
            if len(applied) >= MAX_AUDIT_PER_CHAPTER:
                break
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or "").strip()
            evidence = str(item.get("evidence") or "").strip()
            evidence_norm = re.sub(r"\s+", "", evidence)
            if len(evidence_norm) < 6 or evidence_norm not in normalized:
                continue
            for p in self.promises:
                if (
                    p.get("id") == pid
                    and p.get("status") == "open"
                    and int(p.get("chapter_introduced") or 0) < chapter_id
                ):
                    p["status"] = "resolved"
                    p["resolved_chapter"] = chapter_id
                    p["resolved_by"] = "audit"
                    p["evidence"] = evidence[:120]
                    applied.append(pid)
                    break
        return applied

    # ---- context ----
    def open_promises(self) -> List[Dict[str, Any]]:
        return [p for p in self.promises if p.get("status") == "open"]

    def render_context(
        self, chapter_id: int, total_chapters: int = 0,
    ) -> str:
        """注入写作上下文的账本块；无内容返回空串。"""
        lines: List[str] = []
        opens = sorted(self.open_promises(), key=lambda p: p["chapter_introduced"])
        near_end = total_chapters and int(chapter_id or 0) >= total_chapters - 2
        if opens:
            lines.append("【未回收的伏笔/承诺 — 不得遗忘】")
            for p in opens:
                lines.append(f"- [{p['id']}·第{p['chapter_introduced']}章埋设] {p['text']}")
            if near_end:
                lines.append(
                    "（已接近完本：以上每条必须在剩余章节内回收，"
                    "或由剧情显式说明其悬置去向；禁止无交代地丢弃。）"
                )
            else:
                lines.append("（本章不必全部回收，但不得与之矛盾；回收时请在申报中标记。）")
        numerics = {
            k: v for k, v in self.numeric_states.items()
            if int(v.get("chapter") or 0) >= int(chapter_id or 0) - 2
        }
        if numerics:
            lines.append("【数值状态快照 — 跨章必须连续】")
            for key, v in numerics.items():
                arrow = {"down": "只能减小", "up": "只能增大"}.get(v.get("direction"), "自由")
                lines.append(f"- {key}：第{v.get('chapter')}章为 {v.get('value')}（{arrow}）")
        if self.time_system:
            lines.append(f"【时间体系】全书统一使用：{self.time_system}；禁止引入其它纪年或钟点格式。")
        return "\n".join(lines)


def build_resolution_audit_prompt(
    open_promises: List[Dict[str, Any]], content: str,
) -> tuple:
    """回收审计的 (system, user) prompt。审计员语义从严：
    只有正文明确揭示答案/兑现承诺/解除期限才算回收，提及或推进不算。"""
    system = (
        "你是小说叙事账本的回收审计员。给你一份未回收伏笔清单和一章正文，"
        "判断哪些伏笔被这一章「回收」了。回收=正文明确揭示了该悬念的答案、"
        "兑现了该承诺、或解除/到期了该期限；仅仅被提及、被推进、或悬念被"
        "重复强调都不算回收。宁可漏判不可错判。只输出 JSON 数组，不要解释。"
    )
    lines = ["【未回收伏笔清单】"]
    for p in open_promises:
        lines.append(f"- [{p.get('id')}] {p.get('text')}")
    lines.append("")
    lines.append("【本章正文】")
    lines.append(str(content or ""))
    lines.append("")
    lines.append(
        '输出格式：[{"id": "伏笔编号", "evidence": "证明回收的正文原句'
        '（必须逐字摘抄，不得改写）"}]；没有任何伏笔被回收时输出 []。'
    )
    return system, "\n".join(lines)


def _compare_values(prev: str, curr: str) -> Optional[int]:
    """比较两个数值状态字符串。返回 curr-prev 的符号（1/0/-1），无法比较返回 None。

    支持 mm:ss / hh:mm 计时（7:41、07:12）与纯数字（含中文语境里的阿拉伯数字）。
    """
    def to_number(text: str) -> Optional[float]:
        text = str(text).strip()
        m = re.fullmatch(r"(\d{1,3})[:：](\d{2})", text)
        if m:
            return int(m.group(1)) * 60 + int(m.group(2))
        m = re.fullmatch(r"-?\d+(?:\.\d+)?", text)
        if m:
            return float(m.group(0))
        return None

    a, b = to_number(prev), to_number(curr)
    if a is None or b is None:
        return None
    return (b > a) - (b < a)


def extract_time_system(worldview: Any, timeline: Any = None) -> str:
    """从世界观 rules.time_flow / 时间线事件抽取时间体系描述（M4）。"""
    if isinstance(worldview, str):
        try:
            worldview = json.loads(worldview)
        except Exception:
            worldview = {}
    sample = ""
    if isinstance(timeline, str):
        try:
            timeline = json.loads(timeline)
        except Exception:
            timeline = {}
    if isinstance(timeline, dict):
        for ev in (timeline.get("events") or [])[:1]:
            sample = str(ev.get("time") or "").strip()
    flow = ""
    if isinstance(worldview, dict):
        flow = str((worldview.get("rules") or {}).get("time_flow") or "").strip()
    if sample:
        return f"{sample} 式标记" + (f"（{flow[:60]}）" if flow else "")
    return flow[:80]


def check_time_marker(content: str, time_system: str) -> Optional[str]:
    """M4 时间体系校验：正文出现与 time_system 不符的时间标记则返回描述。

    通用判定困难，只抓 test12 实证的两类漂移：钟点（07:12）与"第N日"，
    当 time_system 本身不含这些格式时告警。"""
    content = str(content or "")
    system = str(time_system or "")
    if not content or not system:
        return None
    findings = []
    if not re.search(r"\d{1,2}[:：]\d{2}", system) and re.search(r"\d{1,2}[:：]\d{2}", content):
        findings.append("钟点式标记（如 07:12）")
    if not re.search(r"第[\dN零一二三四五六七八九十]+日", system) and \
            re.search(r"第[\d零一二三四五六七八九十]+日", content):
        findings.append("「第N日」式标记")
    if not findings:
        return None
    return f"正文使用了 {'、'.join(findings)}，与全书时间体系（{system[:40]}）不符"
