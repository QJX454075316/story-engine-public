"""Preflight quality checks for exported novel chapters."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from ..core.chapter_number import parse_chapter_number


DEFAULT_MIN_CHARS = 2400


@dataclass
class QualityIssue:
    level: str
    code: str
    message: str
    chapter_order: int = 0
    chapter_title: str = ""
    file_name: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "chapter_order": self.chapter_order,
            "chapter_title": self.chapter_title,
            "file_name": self.file_name,
        }


@dataclass
class QualityReport:
    passed: bool
    issues: List[QualityIssue] = field(default_factory=list)
    chapter_count: int = 0
    expected_chapter_count: int = 0
    min_chars: int = DEFAULT_MIN_CHARS

    @property
    def errors(self) -> List[QualityIssue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> List[QualityIssue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "chapter_count": self.chapter_count,
            "expected_chapter_count": self.expected_chapter_count,
            "min_chars": self.min_chars,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def check_export_quality(
    work_path: str,
    chapters: List[Dict[str, Any]],
    min_chars: int = DEFAULT_MIN_CHARS,
    strict: bool = True,
) -> QualityReport:
    """Validate chapters before export.

    Errors block export by default. Warnings are informational unless strict is
    explicitly used by callers for additional policy.
    """
    work_dir = Path(work_path).expanduser().resolve()
    issues: List[QualityIssue] = []
    try:
        from ..world.story_ledger import StoryLedger
        _ledger = StoryLedger.load(work_path)
        _opens = _ledger.open_promises()
        if _opens:
            issues.append(QualityIssue(
                level="warning",
                code="unresolved_promises",
                message=(
                    f"叙事账本有 {len(_opens)} 条未回收伏笔："
                    + "；".join(f"[{p['id']}·第{p['chapter_introduced']}章] {p['text'][:30]}" for p in _opens[:5])
                ),
            ))
    except Exception:
        pass
    expected = _expected_chapter_count(work_dir)
    seen_orders = set()
    seen_titles: Dict[str, Dict[str, Any]] = {}
    chapter_lengths: List[Dict[str, Any]] = []
    seen_paragraphs: Dict[str, Dict[str, Any]] = {}

    if expected and len(chapters) < expected:
        issues.append(QualityIssue(
            level="error",
            code="missing_chapters",
            message=f"大纲预计 {expected} 章，当前仅有 {len(chapters)} 章",
        ))

    for chapter in chapters:
        order = _safe_int(chapter.get("_sort_order") or chapter.get("order") or chapter.get("chapter_id"))
        title = str(chapter.get("title") or "").strip()
        file_name = str(chapter.get("_file_name") or "")
        content = str(chapter.get("content") or "")
        clean = content.strip()
        chapter_lengths.append({
            "order": order,
            "title": title,
            "file_name": file_name,
            "length": len(clean),
        })

        if order in seen_orders:
            issues.append(QualityIssue(
                level="error",
                code="duplicate_order",
                message=f"章节序号重复：第{order}章",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))
        if order:
            seen_orders.add(order)

        title_order = parse_chapter_number(title)
        if order and title_order and title_order != order:
            issues.append(QualityIssue(
                level="error",
                code="title_order_mismatch",
                message=f"章节保存为第{order}章，但标题指向第{title_order}章",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))

        outline_item_index = _outline_item_index(chapter)
        if order and outline_item_index is not None and outline_item_index >= 0:
            expected_order = outline_item_index + 1
            if expected_order != order:
                issues.append(QualityIssue(
                    level="error",
                    code="outline_binding_mismatch",
                    message=f"章节保存为第{order}章，但绑定到大纲第{expected_order}项",
                    chapter_order=order,
                    chapter_title=title,
                    file_name=file_name,
                ))

        if title:
            normalized_title = _normalize_title(title)
            previous = seen_titles.get(normalized_title)
            if previous:
                issues.append(QualityIssue(
                    level="warning",
                    code="duplicate_title",
                    message=f"章节标题重复：{title}",
                    chapter_order=order,
                    chapter_title=title,
                    file_name=file_name,
                ))
            else:
                seen_titles[normalized_title] = {
                    "order": order,
                    "file_name": file_name,
                }

        if len(clean) < min_chars:
            issues.append(QualityIssue(
                level="error",
                code="short_chapter",
                message=f"正文过短：{len(clean)} 字符，低于阈值 {min_chars}",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))

        if _looks_like_broken_json(clean):
            issues.append(QualityIssue(
                level="error",
                code="broken_json_fragment",
                message="正文疑似未解析完成的 JSON 片段",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))

        if (
            title and clean and not _is_generic_chapter_title(title)
            # 装载层已剥过首行标题（导出场景标题由渲染层单独输出）时，
            # 首行必然不是标题——不是缺陷，免查（test13 全书误报根因）
            and not chapter.get("_title_stripped")
        ):
            first_line = clean.splitlines()[0].strip().lstrip("#").strip()
            if first_line != title:
                issues.append(QualityIssue(
                    level="warning",
                    code="title_not_first_line",
                    message="正文首行不是章节标题",
                    chapter_order=order,
                    chapter_title=title,
                    file_name=file_name,
                ))
            title_mentions = clean.count(title)
            if title_mentions > 3:
                issues.append(QualityIssue(
                    level="warning",
                    code="title_repeated_in_body",
                    message=f"章节标题在正文中重复出现 {title_mentions} 次",
                    chapter_order=order,
                    chapter_title=title,
                    file_name=file_name,
                ))

        issues.extend(_duplicate_paragraph_issues(
            clean,
            title=title,
            order=order,
            file_name=file_name,
            seen_paragraphs=seen_paragraphs,
        ))
        summary_count = _abstract_summary_phrase_count(clean)
        if summary_count >= max(5, len(clean) // 700 * 4):
            issues.append(QualityIssue(
                level="warning",
                code="abstract_summary_density",
                message=f"抽象总结句/AI规划痕迹偏多：{summary_count}处",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))
        if _dialogue_sparse(clean):
            issues.append(QualityIssue(
                level="warning",
                code="dialogue_sparse",
                message="长章节缺少对话或人物声音，人物存在感可能偏弱",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))
        if _ending_looks_weak(clean):
            issues.append(QualityIssue(
                level="warning",
                code="weak_chapter_ending",
                message="章节结尾可能过于平收或缺少推进/钩子",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))

    if seen_orders:
        max_order = max(seen_orders)
        missing = [order for order in range(1, max_order + 1) if order not in seen_orders]
        if missing:
            preview = ", ".join(str(x) for x in missing[:10])
            suffix = "..." if len(missing) > 10 else ""
            issues.append(QualityIssue(
                level="error",
                code="order_gap",
                message=f"章节序号缺失：{preview}{suffix}",
            ))

    issues.extend(_length_outlier_issues(chapter_lengths))
    issues.extend(_canon_quality_issues(work_dir))
    passed = not any(issue.level == "error" for issue in issues)
    if strict:
        passed = passed and not any(issue.level == "error" for issue in issues)
    return QualityReport(
        passed=passed,
        issues=issues,
        chapter_count=len(chapters),
        expected_chapter_count=expected,
        min_chars=min_chars,
    )


def format_quality_report(report: QualityReport, limit: int = 20) -> str:
    lines = [
        f"导出前检查: {'通过' if report.passed else '未通过'}",
        f"章节: {report.chapter_count}/{report.expected_chapter_count or report.chapter_count}",
        f"问题: error={len(report.errors)} warning={len(report.warnings)}",
    ]
    for issue in report.issues[:limit]:
        loc = f"第{issue.chapter_order}章" if issue.chapter_order else "全局"
        if issue.chapter_title:
            loc += f"《{issue.chapter_title}》"
        lines.append(f"- [{issue.level}] {issue.code} {loc}: {issue.message}")
    if len(report.issues) > limit:
        lines.append(f"- 还有 {len(report.issues) - limit} 个问题未显示")
    return "\n".join(lines)


def _expected_chapter_count(work_dir: Path) -> int:
    outline_path = work_dir / "outline.json"
    if not outline_path.exists():
        return 0
    try:
        outline = json.loads(outline_path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    items = outline.get("items") if isinstance(outline, dict) else outline
    return len(items) if isinstance(items, list) else 0


def _canon_quality_issues(work_dir: Path) -> List[QualityIssue]:
    if not (work_dir / ".novel" / "canon_os.json").exists():
        return []
    try:
        from ..world.canon_os import CanonOS
        canon = CanonOS.load(str(work_dir))
        public_worldview = _load_public_worldview(work_dir)
        report = canon.health_report(10**9, public_worldview=public_worldview)
    except Exception:
        return [QualityIssue("warning", "canon_unreadable", "Canon OS 状态文件无法解析")]
    issues: List[QualityIssue] = []
    debt = report.get("debt") or {}
    if debt.get("active_nodes"):
        issues.append(QualityIssue(
            "warning",
            "canon_unresolved",
            f"仍有 {debt.get('active_nodes')} 个 Canon 节点未完全公开/正史化",
        ))
    for item in report.get("issues") or []:
        level = "warning" if item.get("level") in ("info", "warning") else "error"
        issues.append(QualityIssue(
            level,
            str(item.get("code") or "canon_issue"),
            str(item.get("message") or "Canon OS 存在状态问题"),
        ))
    return issues


def _load_public_worldview(work_dir: Path) -> Any:
    path = work_dir / "worldviews.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return path.read_text(encoding="utf-8", errors="ignore")


def _looks_like_broken_json(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    if stripped.startswith("{") and not stripped.endswith("}"):
        return True
    if stripped.startswith("[") and not stripped.endswith("]"):
        return True
    if re.match(r'^\{\s*"[^"]+"\s*:', stripped) and '"content"' in stripped[:200]:
        try:
            json.loads(stripped)
        except Exception:
            return True
    return False


def _is_generic_chapter_title(title: str) -> bool:
    return bool(re.fullmatch(r"第\s*\d+\s*章", str(title or "").strip()))


def _normalize_title(title: str) -> str:
    return re.sub(r"\s+", "", str(title or "").strip().lower())


def _safe_int(value: Any) -> int:
    try:
        if value in (None, ""):
            return 0
        text = str(value).strip()
        if text.isdigit():
            return int(text)
        match = re.search(r"\d+", text)
        if match:
            return int(match.group(0))
        return 0
    except (TypeError, ValueError):
        return 0


def _outline_item_index(chapter: Dict[str, Any]) -> int | None:
    for key in ("outline_item_index", "_outline_item_index"):
        if key not in chapter:
            continue
        value = chapter.get(key)
        if value in (None, ""):
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return None


def _duplicate_paragraph_issues(
    text: str,
    title: str,
    order: int,
    file_name: str,
    seen_paragraphs: Dict[str, Dict[str, Any]],
) -> List[QualityIssue]:
    issues: List[QualityIssue] = []
    local_seen = set()
    local_reported = False
    cross_reported = False
    for paragraph in _meaningful_paragraphs(text, title):
        normalized = _normalize_paragraph(paragraph)
        if len(normalized) < 40:
            continue
        if normalized in local_seen and not local_reported:
            issues.append(QualityIssue(
                level="warning",
                code="duplicate_paragraph",
                message="章节内存在重复段落",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))
            local_reported = True
        local_seen.add(normalized)
        previous = seen_paragraphs.get(normalized)
        if previous and previous.get("order") != order and not cross_reported:
            issues.append(QualityIssue(
                level="warning",
                code="cross_chapter_duplicate_paragraph",
                message=f"正文段落与第{previous.get('order')}章重复",
                chapter_order=order,
                chapter_title=title,
                file_name=file_name,
            ))
            cross_reported = True
        else:
            seen_paragraphs.setdefault(normalized, {
                "order": order,
                "file_name": file_name,
            })
    return issues


def _meaningful_paragraphs(text: str, title: str) -> List[str]:
    title_norm = _normalize_paragraph(title)
    paragraphs = [p.strip() for p in re.split(r"\n+", text or "") if p.strip()]
    result = []
    for paragraph in paragraphs:
        cleaned = paragraph.strip().lstrip("#").strip()
        if _normalize_paragraph(cleaned) == title_norm:
            continue
        if len(cleaned) >= 30:
            result.append(cleaned)
    return result


def _normalize_paragraph(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


ABSTRACT_SUMMARY_PHRASES = [
    "轮廓浮现", "基石", "裂痕", "阴影笼罩", "坍缩", "转化为",
    "无法回避", "真相拼图", "危机瞬间", "系统性", "高层介入",
    "职业危机", "命运齿轮", "这意味着", "本质上", "某种意义上",
]


def _abstract_summary_phrase_count(text: str) -> int:
    return sum(str(text or "").count(phrase) for phrase in ABSTRACT_SUMMARY_PHRASES)


def _dialogue_sparse(text: str) -> bool:
    text = str(text or "")
    if len(text) < 1800:
        return False
    quote_count = text.count("“") + text.count("”") + text.count('"')
    colon_dialogue = len(re.findall(r"(^|\n)\s*[^。\n]{1,12}[：:]", text))
    return quote_count + colon_dialogue < 2


def _ending_looks_weak(text: str) -> bool:
    clean = str(text or "").strip()
    if len(clean) < 1200:
        return False
    tail = clean[-180:]
    if clean[-1:] in "，,、；;：:":
        return True
    hook_marks = ["？", "?", "！", "!", "……", "。", "”"]
    if not any(mark in tail for mark in hook_marks):
        return True
    weak_phrases = ["一切才刚刚开始", "新的危机正在到来", "命运的齿轮开始转动"]
    return any(phrase in tail for phrase in weak_phrases)


def _length_outlier_issues(chapter_lengths: List[Dict[str, Any]]) -> List[QualityIssue]:
    values = [item["length"] for item in chapter_lengths if item.get("length", 0) > 0]
    if len(values) < 4:
        return []
    ordered = sorted(values)
    median = ordered[len(ordered) // 2]
    if median <= 0:
        return []
    issues: List[QualityIssue] = []
    for item in chapter_lengths:
        length = item.get("length", 0)
        if length < median * 0.45 or length > median * 1.9:
            issues.append(QualityIssue(
                level="warning",
                code="chapter_length_outlier",
                message=f"章节长度 {length} 与中位数 {median} 差异较大",
                chapter_order=item.get("order", 0),
                chapter_title=item.get("title", ""),
                file_name=item.get("file_name", ""),
            ))
    return issues
