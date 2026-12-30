"""Export complete novel text from a work folder."""

import json
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.storage import strip_leading_title
from .quality import QualityReport, check_export_quality, format_quality_report


@dataclass
class ExportResult:
    output_path: Path
    chapter_count: int
    char_count: int
    format: str
    quality_report: Optional[QualityReport] = None


def export_novel(
    work_path: str,
    output_path: Optional[str] = None,
    fmt: str = "txt",
    include_summary: bool = False,
    allow_issues: bool = False,
    min_chars: int = 2400,
    with_report: bool = False,
) -> ExportResult:
    """Export all chapter JSON files in a work folder into one TXT/Markdown file."""
    work_dir = Path(work_path).expanduser().resolve()
    fmt = (fmt or "txt").lower().lstrip(".")
    if fmt not in {"txt", "md", "epub"}:
        raise ValueError("format must be txt, md or epub")
    chapters = load_export_chapters(work_dir)
    if not chapters:
        raise ValueError("no chapters found to export")
    quality_report = check_export_quality(
        str(work_dir),
        chapters,
        min_chars=min_chars,
    )
    if not allow_issues and not quality_report.passed:
        raise ValueError(format_quality_report(quality_report))

    title = _load_title(work_dir)
    out_path = _resolve_output_path(work_dir, title, output_path, fmt)
    if fmt == "epub":
        _write_epub(out_path, title, chapters, include_summary=include_summary)
    else:
        text = _render_export(title, chapters, fmt=fmt, include_summary=include_summary)
        _atomic_write_text(out_path, text)
    if with_report:
        report_path = out_path.with_suffix(out_path.suffix + ".quality.json")
        _atomic_write_text(report_path, json.dumps(quality_report.to_dict(), ensure_ascii=False, indent=2))
    return ExportResult(
        output_path=out_path,
        chapter_count=len(chapters),
        char_count=sum(len(ch.get("content", "") or "") for ch in chapters),
        format=fmt,
        quality_report=quality_report,
    )


def load_export_chapters(work_dir: Path) -> List[Dict[str, Any]]:
    """Load chapters from chapters/*.json with tolerant ordering."""
    chapters_dir = work_dir / "chapters"
    if not chapters_dir.exists():
        return []

    chapters: List[Dict[str, Any]] = []
    for index, path in enumerate(sorted(chapters_dir.glob("*.json")), start=1):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        content = str(data.get("content") or data.get("raw_response") or "").strip()
        if not content:
            continue
        chapter = dict(data)
        chapter["_file_index"] = index
        chapter["_file_name"] = path.name
        chapter["_sort_order"] = _chapter_order(chapter, path, index)
        chapter["title"] = _chapter_title(chapter)
        # 正文首行的标题由 storage 层（chapter_content_with_title）拼上，
        # 导出时标题由渲染层单独输出，不剥离会重复一次（test12 实测）
        chapter["content"] = strip_leading_title(chapter["title"], content).strip()
        # 记录剥离事实：质量检查的 title_not_first_line 据此免除
        # （test13 实测：剥完再查首行=标题，全书稳定误报）
        chapter["_title_stripped"] = chapter["content"] != content
        chapters.append(chapter)

    chapters.sort(key=lambda ch: (ch.get("_sort_order", 0), ch.get("_file_name", "")))
    return chapters


def _render_export(
    title: str,
    chapters: List[Dict[str, Any]],
    fmt: str,
    include_summary: bool,
) -> str:
    parts: List[str] = []
    if fmt == "md":
        parts.append(f"# {title}")
        for chapter in chapters:
            parts.append(f"## {chapter['title']}")
            if include_summary and chapter.get("summary"):
                parts.append(f"> {str(chapter['summary']).strip()}")
            parts.append(chapter["content"].strip())
            parts.append("")
    else:
        parts.append(title)
        parts.append("")
        for chapter in chapters:
            parts.append(chapter["title"])
            parts.append("")
            if include_summary and chapter.get("summary"):
                parts.append(f"本章摘要：{str(chapter['summary']).strip()}")
                parts.append("")
            parts.append(chapter["content"].strip())
            parts.append("")
    return "\n\n".join(part for part in parts if part is not None).rstrip() + "\n"


def _write_epub(path: Path, title: str, chapters: List[Dict[str, Any]], include_summary: bool) -> None:
    """Write a minimal standards-friendly EPUB without external dependencies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "wb",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
        with zipfile.ZipFile(tmp_path, "w") as zf:
            zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
            zf.writestr("META-INF/container.xml", """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>""")
            manifest_items = []
            spine_items = []
            nav_links = []
            for idx, chapter in enumerate(chapters, start=1):
                file_name = f"chapter_{idx:03d}.xhtml"
                item_id = f"chap{idx}"
                manifest_items.append(f'<item id="{item_id}" href="{file_name}" media-type="application/xhtml+xml"/>')
                spine_items.append(f'<itemref idref="{item_id}"/>')
                nav_links.append(f'<li><a href="{file_name}">{_xml_escape(chapter["title"])}</a></li>')
                zf.writestr(f"OEBPS/{file_name}", _chapter_xhtml(chapter, include_summary))
            zf.writestr("OEBPS/nav.xhtml", f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
<head><title>{_xml_escape(title)}</title></head>
<body><nav epub:type="toc" xmlns:epub="http://www.idpf.org/2007/ops"><ol>{''.join(nav_links)}</ol></nav></body>
</html>""")
            manifest_items.append('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
            zf.writestr("OEBPS/content.opf", f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">ai-novel-agent-{_safe_filename(title)}</dc:identifier>
    <dc:title>{_xml_escape(title)}</dc:title>
    <dc:language>zh-CN</dc:language>
  </metadata>
  <manifest>{''.join(manifest_items)}</manifest>
  <spine>{''.join(spine_items)}</spine>
</package>""")
        os.replace(str(tmp_path), str(path))
        tmp_path = None
    finally:
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _chapter_xhtml(chapter: Dict[str, Any], include_summary: bool) -> str:
    title = _xml_escape(chapter["title"])
    paragraphs = []
    if include_summary and chapter.get("summary"):
        paragraphs.append(f"<blockquote>{_xml_escape(str(chapter['summary']).strip())}</blockquote>")
    for paragraph in str(chapter["content"]).strip().splitlines():
        paragraph = paragraph.strip()
        if paragraph:
            paragraphs.append(f"<p>{_xml_escape(paragraph)}</p>")
    return f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
<head><title>{title}</title></head>
<body><h1>{title}</h1>{''.join(paragraphs)}</body>
</html>"""


def _xml_escape(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _load_title(work_dir: Path) -> str:
    meta_path = work_dir / ".novel" / "meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            title = str(meta.get("title") or "").strip()
            if title:
                return title
        except Exception:
            pass
    return work_dir.name or "未命名作品"


def _resolve_output_path(work_dir: Path, title: str, output_path: Optional[str], fmt: str) -> Path:
    if output_path:
        path = Path(output_path).expanduser()
        if path.suffix:
            return path.resolve()
        return (path / f"{_safe_filename(title)}.{fmt}").resolve()
    return (work_dir / "exports" / f"{_safe_filename(title)}.{fmt}").resolve()


def _chapter_order(chapter: Dict[str, Any], path: Path, fallback: int) -> int:
    for key in ("order", "chapter_order", "chapterIndex", "chapter_id"):
        value = chapter.get(key)
        try:
            if value in (None, ""):
                continue
            text = str(value).strip()
            if text.isdigit():
                return int(text)
            match = re.search(r"\d+", text)
            if match:
                return int(match.group(0))
        except (TypeError, ValueError):
            pass
    match = re.match(r"^(\d+)", path.stem)
    if match:
        return int(match.group(1))
    return fallback


def _chapter_title(chapter: Dict[str, Any]) -> str:
    title = str(chapter.get("title") or "").strip()
    if title:
        return title
    order = chapter.get("_sort_order") or chapter.get("order") or chapter.get("_file_index") or 1
    return f"第{order}章"


def _safe_filename(name: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\n\r\t]', "_", name).strip(" .")
    return safe[:80] or "未命名作品"


def default_export_min_chars(default: int = 2400) -> int:
    """Default --min-chars, linked to the active style pack's word floor."""
    try:
        from ..writing.style_packs import resolve_export_min_chars
        return resolve_export_min_chars(default=default)
    except Exception:
        return default


def _atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Atomically write export text, preserving the old file if writing fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding=encoding,
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp_path), str(path))
        tmp_path = None
    finally:
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
